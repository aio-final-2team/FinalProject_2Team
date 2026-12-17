"""커밋된 A 배정만 실행한다. 분류와 각 항목은 독립된 선점·저장 단위다."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import datetime, timedelta
from time import monotonic
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import text

from agents.compare import holds
from agents.graphs.dispatch import _save, dispatch
from agents.graphs.role_tools import stopped
from agents.graphs.role_worker import run_worker
from agents.guardrails.sensitive import mask_nested
from agents.llm import OpenAIModel, keep_trace
from app.core.constants import CARE_REQUEST_TYPES
from app.core.db import transaction
from app.core.memory_context import dialogue_window
from app.core.request_id import active_trace_id
from app.core.schedule import KST
from app.modules.cards import commands as cards
from app.modules.memories.records import draft_run
from app.modules.consultations.event_checks import CalendarEvent, review_payload
from app.modules.orchestration import flow_audit, store
from app.modules.orchestration.interfaces import CardDraft, Incident, OwnerPorts, Report, RoleResult, WorkItem
from app.modules.orchestration.scope import build_scope
from app.modules.requests import audit, commands, supervisor
from app.modules.requests.events import record, set_status

log = logging.getLogger(__name__)
INTERVAL = timedelta(minutes=5)
SOURCES = ("request", "consult_prep", "consult_summary", "event_check")


class _Ports:
    def __init__(self, *modules, **overrides):
        self.modules = modules
        vars(self).update(overrides)

    def __getattr__(self, name):
        for module in self.modules:
            if hasattr(module, name):
                return getattr(module, name)
        raise AttributeError(name)


def owner_ports(note_review=None, *, consult_body=None):
    from app.modules.consultations import commands as schedule, event_checks, ports as slots, preparation
    from app.modules.daily_notes import ports as notes, review
    from app.modules.documents import ports as documents, reply_service
    from app.modules.memories import memories, saved_answers
    from app.modules.photos.ports import PhotoTools

    def save_card(conn, org, key, draft):
        save = schedule.save_proposal if draft.kind == "consult_slots" else cards.save_card
        return save(conn, org, key, draft)

    def review_care(conn, org, event, item):
        # 추가 돌봄은 검토만 요청한다. 보호자가 선택한 돌봄만 양식을 채울 수 있다.
        if event.source_kind == "request" and item.work_type != event.request_type:
            return RoleResult(item, needs_info=("보호자에게 돌봄 신청을 확인해 주세요.",))
        return notes.review_care(conn, org, event, item)

    def consult_slots(conn, org, scope, day, rid):
        from app.modules.consultations.slots import fallback_preference
        from app.modules.requests.requests import _slot_candidates

        # 무모델 경로의 기본 날짜가 오늘이면 서버가 마지막 희망 글에서 날짜 범위를 복원한다.
        if day != scope.today:
            return slots.consult_slots(conn, org, scope, day, rid)
        req = commands.get_request(conn, org, rid)
        if (req["classroom_id"], req["child_id"], req["requester_id"], req["assignee_id"]) != (
                scope.classroom_id, scope.child_id, scope.guardian_id, scope.teacher_id):
            raise PermissionError("상담 대상 불일치")
        body = consult_body or next(m["body"] for m in reversed(commands.messages(conn, org, rid))
                                    if m["sender_role"] == "parent")
        now = datetime.now(KST)
        preference = fallback_preference(body, now)
        if preference and preference.get("date_from") == day.isoformat():
            if consult_body:
                return slots.available(conn, org, req, scope.teacher_id, day, body) if scope.teacher_id else []
            return slots.consult_slots(conn, org, scope, day, rid)
        return _slot_candidates(conn, req, scope.teacher_id, now, preference)

    return OwnerPorts(transaction, store, commands, _Ports(cards, save_card=save_card), PhotoTools(),
                      _Ports(notes, note_review or review, review_care=review_care),
                      _Ports(slots, schedule, preparation, event_checks, consult_slots=consult_slots),
                      _Ports(documents, reply_service), memories.load_tones, memories.load_preferences,
                      memories.load_child_notes, saved_answers.find_saved_answer)


def _request(conn, event, *, lock=False):
    org, rid = event.org_id, event.source_id
    req = commands.get_request(conn, org, rid, lock=lock)
    messages = commands.messages(conn, org, rid)
    latest = max(m["id"] for m in messages if m["sender_role"] == "parent")
    if latest != event.input_version or req["status"] in ("completed", "rejected"):
        return None, ""
    return req, supervisor.Dialogue([m for m in messages if m["id"] <= latest])


def _incident(conn, row):
    org, source, kind = row["org_id"], UUID(row["source_id"]), row["source_kind"]
    teacher = commands._user(org, row["teacher_id"], "teacher") if row["teacher_id"] else None
    req = None
    if kind == "request":
        req = commands.get_request(conn, org, source)
        actor = commands._user(org, req["requester_id"], "parent")
    elif kind == "event_check":
        from app.modules.documents import ingest
        doc = ingest._row(conn, org, source)
        actor = commands._user(org, doc["uploaded_by"], "teacher", "director")
    else:
        actor = teacher
    scope = build_scope(conn, org, actor, classroom_id=row["classroom_id"], child_id=row["child_id"],
                        teacher=teacher, request_id=source if req else None)
    return Incident(org, row["incident_id"], kind, source, row["input_version"], req and req["type"],
                    scope, row["trace_id"])


def _notify_followup(conn, req, reviews):
    from app.modules.notifications.notifications import enqueue

    if not reviews or req["type"] in CARE_REQUEST_TYPES:
        return
    # 마지막 글까지의 상태 전이를 본다. 분류만 끝난 동안에는 접수를 다시 연 글의 알림이 아직 남아 있다.
    event = conn.execute(text("""
        SELECT id,created_at,action,to_status FROM events
        WHERE org_id=:org AND request_id=:rid AND to_status <> 'classified'
          AND id <= (SELECT id FROM events WHERE org_id=:org AND request_id=:rid
                     AND action='message_added' AND detail->>'message_id'=:mid)
        ORDER BY id DESC LIMIT 1
    """), dict(org=req["org_id"], rid=req["id"], mid=str(reviews[0]["input_version"]))).mappings().first()
    if not event or event["action"] != "message_added" or event["to_status"] != "received":
        return
    for review in reviews:
        if not review["card_id"] or review["status"] in ("done", "rejected"):
            continue
        recipient = review["assignee_id"] or conn.scalar(text("""
            SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1
        """), dict(org=req["org_id"]))
        if recipient:
            enqueue(conn, dict(event, card_id=review["card_id"]), req, recipient, "parent_message")


def _advance(conn, req, claim, result):
    org, key = req["org_id"], claim.dispatch_id
    if req["type"] in CARE_REQUEST_TYPES or req["status"] in ("sent_or_booked", "on_hold"):
        return
    reviews = cards.reviews(conn, org, key)
    _notify_followup(conn, req, reviews)
    if req["status"] == "escalated" or result.item.work_type != req["type"]:
        return
    if any(r.needed == "human" for r in result.reports):
        # 원장 알림은 카드 주인이 이미 기록했다.
        set_status(conn, req, "escalated", action="assigned", dispatch_id=str(key))
    else:
        for review in reviews:
            if not review["card_id"]:
                continue
            card = cards.get_card(conn, org, review["card_id"])
            if card["kind"] == "consult_slots":
                set_status(conn, req, "needs_info", action="info_requested", card=card)
            elif card["kind"] == "reply_draft":
                record(conn, req, "drafted", card=card, actor_type="agent", agent_name="document")
                set_status(conn, req, "awaiting_review", action="checked", card=card,
                           actor_type="agent", agent_name="checker")


class _Superseded(Exception):
    pass


@draft_run("reply", "request")
def _extra_reply(event, item, sources):
    """추가 답변도 보호자 범위와 해당 업무의 자료 제한을 적용하고 검토안만 반환한다."""
    from agents.graphs import answer
    from app.modules.documents import answer as documents, reply_service

    with transaction() as conn:
        req = reply_service.request_input(conn, event)
        if not reply_service.current_input(conn, req, event.input_version) or req["urgency"] == "urgent":
            return reply_service.SkippedReply(item)
        body = supervisor.safe_body(req["body"])[slice(*item.evidence_span)]
        req.update(body=body, type=item.work_type)
        candidates = reply_service._candidates(conn, event.scope, req, sources)
    draft = answer.write_answer(body, mask_nested(candidates), reply_service._Model("DOCUMENT"),
                                reply_service._Model("CHECKER"), today=event.scope.today,
                                who=documents.request_who(req), reply_card=True)
    return RoleResult(item, (CardDraft("reply_draft", item.work_type, dict(draft, text=answer.card_text(draft))),))


class _Run:
    """04가 처음엔 분류 선점을, 후속 배정엔 그 업무를 보고한 항목의 선점을 넘긴다."""

    def __init__(self, event, root, body, inputs):
        self.event, self.root, self.body, self.inputs = event, root, body, inputs
        self.claims, self.timeouts, self.plan = {}, set(), {}
        self.reply_deadline = None
        self.save_by = monotonic() + INTERVAL.total_seconds() - 5
        owners = owner_ports()
        self.reply = owners.reply
        self.ports = replace(owners, transaction=self.transaction, reply=_Ports(owners.reply, draft_answer=self.draft),
                              store=_Ports(store, register_items=self.register, claim=self.claim, complete=self.complete),
                              requests=_Ports(commands, save_classification=self.classify))

    def draft(self, event, item, sources):
        from app.modules.requests import runner

        self.reply_deadline = min(self.save_by, monotonic() + runner.AI_TIMEOUT_SECONDS)
        if monotonic() >= self.reply_deadline:
            self.timeouts.add(item)
            return _manual(item, runner.HANDOFF_FACTS["ai_timeout"])
        write = self.reply.draft_answer if not event.request_type or item.work_type == event.request_type else _extra_reply
        future = runner.start(write, event, item, sources)
        try:
            return future.result(timeout=max(0, self.reply_deadline - monotonic()))
        except TimeoutError:
            if future.done():
                return future.result()
            self.timeouts.add(item)
            return _manual(item, runner.HANDOFF_FACTS["ai_timeout"])

    def json(self, system, user):
        if self.event.request_type:
            system += """
items에 마지막 보호자 글의 업무마다 분류 칸과 work_type, quote를 원문 순으로 넣는다. 공백 외에는 빠짐없이 그대로 나눈다.
선택 유형을 유지하고 명시된 다른 업무도 각각 분리한다. inquiry(문의), complaint(민원), consultation(면담),
pickup(귀가), medication(투약)만 쓴다. 복합 글은 유형별로 묶고 단일 문의의 여러 질문은 따로 나눈다.
귀가의 pickup_relation, pickup_time 또는 투약의 medication_name, medication_dose, medication_time을 그대로 인용한다."""
        with audit.incident_run(self.event, "supervisor"):
            return OpenAIModel("SUPERVISOR").json(system, user)

    def split(self, whole, pieces):
        """분류와 모든 항목을 함께 등록한 뒤 항목별 재개 경로로 실행한다."""
        event, keys = self.event, []
        items = tuple(WorkItem(i, job, span) for i, (job, span, _) in enumerate(pieces, 1))
        with self.transaction() as conn:
            if supervisor.record_classification(conn, self.ports.requests, event, whole):
                next(self.plan[i] for i, (job, _, _) in enumerate(pieces, 1) if job == event.request_type)["repeat"] = True
            keys = self.register(conn, event.org_id, self.root, items)
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(keep_trace(run_dispatch), keys))

    @contextmanager
    def transaction(self):
        with transaction() as conn:
            try:
                yield conn
            except _Superseded:
                return
            if done := getattr(conn, "_completed_item", None):
                _advance(conn, *done)

    def classify(self, conn, org, rid, fields):
        if not _request(conn, self.event, lock=True)[0]:
            store.register_items(conn, org, self.root, ())
            raise _Superseded
        commands.save_classification(conn, org, rid, audit.from_plan(fields, self.plan))

    def register(self, conn, org, parent, items):
        keys = store.register_items(conn, org, parent, items)
        for key, item in zip(keys, items, strict=True):
            if fields := self.plan.get(item.seq):
                flags = {k: fields[k] for k in ("risk_level", "urgency", "intent", "out_of_scope_kind",
                                                "repeat", "care_spans") if k in fields}
                record(conn, {"id": self.event.source_id, "org_id": org}, "assigned", dispatch_id=str(key), flags=flags,
                       **audit.classification(fields))
        return keys

    def claim(self, conn, org, key, until):
        if current := store.claim(conn, org, key, datetime.now(KST) + INTERVAL):
            self.claims[key] = current
            return current

    def complete(self, conn, org, claim, result):
        if self.event.request_type:
            from app.modules.orchestration.staff_instructions import _verified
            from app.modules.requests import redraft

            req, _ = _request(conn, self.event, lock=True)
            if not req:
                store.complete(conn, org, claim, RoleResult(result.item))
                raise _Superseded
            verify = redraft.recheck_reply if result.item.work_type == req["type"] else _verified
            checked = verify(conn, self.event.scope, result)
            if checked is not result:
                # 같은 선점과 트랜잭션에 보류한 결과만 저장하고 옛 문안 저장은 중단한다.
                owners = replace(self.ports, transaction=lambda: nullcontext(conn), store=store)
                _save(owners, self.event, claim, checked, self.inputs)
                _advance(conn, req, claim, checked)
                raise _Superseded
            if result.item in self.timeouts:
                record(conn, req, "checked", handoff_reason="ai_timeout", dispatch_id=str(claim.dispatch_id))
            conn._completed_item = (req, claim, result)
        store.complete(conn, org, claim, result)

    def execute(self, row):
        event = self.event
        if row["seq"] is None:
            model = self if os.getenv("LLM_MODEL_SUPERVISOR") and os.getenv("OPENAI_API_KEY") else None
            if event.request_type and model:
                from app.modules.requests.requests import mixed_items

                kind = event.request_type
                proposal = supervisor.classify_request(kind, dialogue_window(supervisor.safe_body(self.body))[1], self)
                whole, pieces = mixed_items(kind, self.body, proposal)
                if whole["urgency"] == "urgent":
                    proposal = dict(proposal, urgency="urgent")
                # 옛 대화까지 인용해 거절한 복합 계획을 단일 유형 분류에서 다시 열지 않는다.
                if not pieces and isinstance(proposal.get("items"), list) and any(
                        isinstance(p, dict) and p.get("work_type") != kind for p in proposal["items"]):
                    proposal = dict(proposal, items=[])
                model = SimpleNamespace(json=lambda *_: proposal)
                planned_whole, planned_pieces = (whole, pieces) if pieces else supervisor.classify_items(kind, self.body, model)
                self.plan = audit.plan(kind, planned_whole, planned_pieces, proposal)
                if pieces:
                    return self.split(whole, pieces)
            return dispatch(event, self.ports, self.root, lease_until=datetime.now(KST) + INTERVAL,
                            body=self.body, inputs=self.inputs, supervisor=model)
        # 분류가 이미 닫힌 경우 원문 위치와 배정 키를 재사용한다. 완료한 형제 항목은 호출하지 않는다.
        item = _item(row)
        with transaction() as conn:
            req = _request(conn, event)[0] if event.request_type else None
            fields, part = self.flags(conn, req, row, item)
        stop = holds.classification(fields)
        result = RoleResult(item)
        if not (stop and stop.skip_worker) and fields.get("intent") != "notice":
            # 인용 경계가 민감값 한가운데에 있어도 전체에서 가린 뒤에 자른다.
            masked = supervisor.safe_body(self.body)
            part = masked[slice(*item.evidence_span)] if item.evidence_span else masked
            if item.work_type == "consultation" and part != self.body:
                self.ports = replace(self.ports, schedule=owner_ports(consult_body=part).schedule)
            result, = run_worker(self.ports, event, [(item, part, fields)], self.inputs, None)
            if "care_spans" in fields and result.needs_info:
                facts = " ".join(part[a:b] for a, b in fields["care_spans"])
                label = "귀가 인계자와 시각" if item.work_type == "pickup" else "투약명과 용량"
                payload = dict(text=f"{label} 확인 필요 {facts}".strip(), evidence_ids=[str(event.source_id)])
                result = replace(result, cards=(CardDraft("needs_info", item.work_type, payload),), needs_info=())
            result, = self.ports.final_check(event, (result,))
            result = flow_audit.checked(result, self.ports.final_check)
        if fields.get("repeat"):
            result = replace(result, reports=(*result.reports, Report("반복 민원")))
        _save(self.ports, event, self.root, stopped(result, stop), self.inputs)

    def flags(self, conn, req, row, item):
        part = self.body[slice(*item.evidence_span)] if item.evidence_span else self.body
        if not req:
            return {}, part
        flags = conn.scalar(text("""
            SELECT detail->'flags' FROM events WHERE request_id=:rid AND action='assigned'
            AND detail->>'dispatch_id'=:key AND detail ? 'flags'
        """), dict(rid=req["id"], key=str(row["id"])))
        fields = supervisor.validate_proposal(item.work_type, part, {})
        fields.update(flags or {k: req[k] for k in ("risk_level", "urgency", "intent") if req[k]})
        if req["urgency"] == "urgent":
            fields["urgency"] = "urgent"
        return fields, part

    def handoff(self, reason):
        from app.modules.requests.runner import HANDOFF_FACTS

        event, org = self.event, self.event.org_id
        with transaction() as conn:
            req = _request(conn, event, lock=True)[0] if event.request_type else None
            root = store.get_dispatch(conn, org, self.root.dispatch_id, lock=True)
            if root["status"] == "open" and root["attempt"] == self.root.attempt:
                if root["seq"] is None:
                    if req:
                        fields, pieces = supervisor.classify_items(event.request_type, self.body, None)
                        supervisor.record_classification(conn, commands, event, fields)
                        items = tuple(WorkItem(i, job, span) for i, (job, span, _) in enumerate(pieces, 1))
                    else:
                        items = () if event.request_type else (WorkItem(1, event.source_kind),)
                    for key in store.register_items(conn, org, self.root, items):
                        self.claim(conn, org, key, None)
                else:
                    self.claims[root["id"]] = self.root
        for key, claim in list(self.claims.items()):
            with transaction() as conn:
                req = _request(conn, event, lock=True)[0] if event.request_type else None
                row = store.get_dispatch(conn, org, key, lock=True)
                if row["status"] != "open" or row["attempt"] != claim.attempt:
                    continue
                item = _item(row)
                result = RoleResult(item)
                if req or not event.request_type:
                    fields, _ = self.flags(conn, req, row, item)
                    stop = holds.classification(fields)
                    if (stop and stop.skip_worker) or fields.get("intent") == "notice":
                        result = stopped(result, stop)
                    elif req and item.work_type in ("inquiry", "complaint"):
                        result = _manual(item, HANDOFF_FACTS[reason])
                    else:
                        result = RoleResult(item, reports=(Report(HANDOFF_FACTS[reason]),))
                    record(conn, req or {"org_id": org, "id": None}, "checked", handoff_reason=reason, dispatch_id=str(key))
                _save(replace(self.ports, transaction=lambda: nullcontext(conn), store=store), event, claim, result, {})
                if req:
                    _advance(conn, req, claim, result)


def _manual(item, problem):
    check = dict(passed=False, issues=[dict(field="출처", problem=problem)], attempt=0)
    return RoleResult(item, (CardDraft("reply_draft", "manual", {"check_result": check}),))


def _item(row):
    span = (row["evidence_start"], row["evidence_end"]) if row["evidence_start"] is not None else None
    return WorkItem(row["seq"], row["work_type"], span)


_RECHECK_SOURCES = ("photo", "daily_note")


def _recheck(conn, row):
    from app.core import scope
    from app.modules.daily_notes import review, runner
    from app.modules.photos import ports

    org, key = row["org_id"], row["id"]
    claim = store.claim(conn, org, key, datetime.now(KST) + INTERVAL)
    if not claim:
        return
    item = _item(row)
    if conn.scalar(text("""
        SELECT 1 FROM agent_dispatch WHERE org_id=:org_id AND classroom_id=:classroom_id
          AND source_kind=:source_kind AND source_id=:source_id AND input_version>:input_version
    """), row):
        return store.complete(conn, org, claim, RoleResult(item))
    if row["source_kind"] == "photo":
        from app.core.errors import ApiError

        # 원장이 올린 사진에는 teacher_id가 없다. 재점검을 요청한 교직원의 현재 권한을 확인한다.
        actor_id = conn.scalar(text("""
            SELECT e.actor_id FROM events e JOIN agent_reviews r ON e.detail->>'review_id'=r.id::text
            WHERE e.org_id=:org AND r.org_id=:org AND r.dispatch_id=:key AND e.action='checked'
              AND e.actor_type='user' AND e.detail->>'review_action'='recheck' ORDER BY e.id DESC LIMIT 1
        """), dict(org=org, key=key))
        try:
            actor = commands._user(org, actor_id, "teacher", "director")
            target = build_scope(conn, org, actor, classroom_id=row["classroom_id"], child_id=row["child_id"])
        except (ApiError, PermissionError):
            report = Report("사진 재점검 요청자의 권한을 확인할 수 없어요.")
            store.complete(conn, org, claim, RoleResult(item, reports=(report,)))
            cards.save_review(conn, org, key, CardDraft("director_report", "human", {"summary": report.reason}))
            return
        event = Incident(org, row["incident_id"], "photo", UUID(row["source_id"]), row["input_version"],
                         None, target, row["trace_id"])
        result = ports.review_photos(conn, org, event, item)
        _save(replace(owner_ports(), transaction=lambda: nullcontext(conn)), event, claim, result, {})
        return

    # 반 전체의 현재 근거만 재검사한다. 초안 재생성과 보류 해제는 기존 교사 결정을 따른다.
    if review.batch(conn, UUID(row["source_id"]))["status"] == "done":
        return store.complete(conn, org, claim, RoleResult(item))
    teacher = commands._user(org, row["teacher_id"], "teacher")
    batch = scope.note_input_in_scope(teacher, UUID(row["source_id"]), connection=conn)
    if (batch["author_id"], batch["classroom_id"]) != (teacher.id, row["classroom_id"]):
        raise PermissionError("마감 대상이 달라요")
    target = build_scope(conn, org, teacher, classroom_id=row["classroom_id"])
    payload = runner._payload(conn, dict(batch, target=target))
    result = stopped(RoleResult(item), holds.empty_close(*runner.close_inputs(payload)))
    if not result.holds and (hold := review.supplies_check(conn, target, batch["note_date"], payload["supplies"])):
        result = RoleResult(item, holds=(hold,))
    store.complete(conn, org, claim, result)


def run_dispatch(dispatch_id, *, handoff=False):
    from app.modules.requests import runner

    with transaction() as conn:
        row = conn.execute(text("SELECT * FROM agent_dispatch WHERE id=:id AND status='open'"),
                           dict(id=dispatch_id)).mappings().one_or_none()
        if not row or row["lease_until"]:
            return
        if row["source_kind"] in _RECHECK_SOURCES and row["seq"] is not None and row["attempt"] > 1:
            return _recheck(conn, row)
        if row["source_kind"] not in SOURCES:
            return
        event = _incident(conn, row)
        org, inputs, body = event.org_id, {}, ""
        if event.request_type:
            req, body = _request(conn, event, lock=True)
        claim = store.claim(conn, org, row["id"], datetime.now(KST) + INTERVAL)
        if not claim:
            return
        if event.request_type and not req:
            if row["seq"] is None:
                store.register_items(conn, org, claim, ())
            else:
                store.complete(conn, org, claim, RoleResult(_item(row)))
            return
        if event.source_kind == "event_check" and not handoff:
            return _run_events(conn, event, claim, row)
    token = active_trace_id.set(event.trace_id)
    try:
        run = _Run(event, claim, body, inputs)
        if handoff:
            return run.handoff("card_missing")
        future = runner.start(run.execute, row)
        timeout = runner.AI_TIMEOUT_SECONDS
        while not wait([future], timeout).done:
            # 같은 담당이 다음 항목을 시작해도 이전 항목의 제한을 물려받지 않는다.
            if run.reply_deadline is None or (timeout := run.reply_deadline - monotonic() + 5) <= 0:
                return run.handoff("ai_timeout")
        try:
            future.result()
        except Exception as exc:
            log.warning("A 배정 실행 실패 id=%s error_type=%s", dispatch_id, type(exc).__name__)
            run.handoff("ai_failed")
    finally:
        active_trace_id.reset(token)


def _run_events(conn, event, claim, row):
    """행사명·날짜 순으로 점검과 후속 정정 자리를 한 쌍씩 둔다. 두 담당 모두 외부 호출이 없다."""
    from app.modules.consultations import event_checks
    from app.modules.documents import ingest
    from app.modules.notifications.notifications import enqueue

    org, scope = event.org_id, event.scope
    calendar = [CalendarEvent(k, v) for k, v in ingest.event_check_calendar(conn, org, scope, event.source_id).items()]
    owners = replace(owner_ports(), transaction=lambda: nullcontext(conn))
    items = tuple(WorkItem(2 * i + 1, "event_check") for i in range(len(calendar))) if row["seq"] is None else (_item(row),)
    keys = store.register_items(conn, org, claim, items) if row["seq"] is None else [claim.dispatch_id]
    pending = list(zip(items, keys, strict=True))
    for item, key in pending:
        data = {}
        current = claim if key == claim.dispatch_id else store.claim(conn, org, key, datetime.now(KST) + INTERVAL)
        if not current:
            continue
        index = (item.seq - 1) // 2
        source = calendar[index] if index < len(calendar) else CalendarEvent("", [])
        name = source.key
        if item.work_type == "correction" and name:
            data = dict(event_checks.schedule_read(conn, org, event, name), event_key=name)
        elif item.work_type == "event_check" and any(r["document_id"] == event.source_id for r in source.rows):
            data = event_checks.event_inputs(conn, event, current, source)
        if not data:
            result = stopped(RoleResult(item), holds.Stop("H3", review_payload(name, data)["summary"]))
            if teacher := commands.homeroom_teacher(conn, row, lock=True):
                notice = record(conn, dict(org_id=org, id=None), "checked", dispatch_id=str(key), trace_id=event.trace_id)
                enqueue(conn, notice, None, teacher, "needs_info", f"행사 날짜를 확인해 주세요. 문서 {event.source_id}",
                        dedupe_key=f"event_check:{event.incident_id}:{teacher}")
        else:
            result, = run_worker(owners, event, [(item, "", {})], data, None)
            if item.work_type == "event_check" and (result.cards or any(h.code == "H1" for h in result.holds)):
                draft = CardDraft("director_report", "event_check", review_payload(name, data))
                result = replace(result, cards=(draft,))
        result, = owners.final_check(event, (result,))
        result = flow_audit.checked(result, owners.final_check)
        if item.work_type == "event_check" and any(h.code == "H1" for h in result.holds):
            if teacher := commands.homeroom_teacher(conn, row, lock=True):
                notice = record(conn, dict(org_id=org, id=None), "checked", dispatch_id=str(key), trace_id=event.trace_id)
                enqueue(conn, notice, None, teacher, "needs_info",
                        f"{review_payload(name, data)['summary']} 확인해 주세요. 문서 {event.source_id}",
                        dedupe_key=f"event_check:{event.incident_id}:{teacher}:{item.seq}")
        if any(r.needed == "correction" for r in result.reports):
            follow = WorkItem(item.seq + 1, "correction")
            follow_id, = store.register_items(conn, org, current, (follow,))
            pending.append((follow, follow_id))
        _save(owners, event, current, result, data)


def run_source(kind, source_id):
    source_id = UUID(str(source_id))
    with transaction() as conn:
        if store.started_design(conn, kind, source_id) == "legacy":
            return False
        keys = conn.scalars(text("""
            SELECT id FROM agent_dispatch WHERE source_kind=:kind AND source_id=:id
              AND status='open' AND lease_until IS NULL ORDER BY input_version,seq
        """), dict(kind=kind, id=str(source_id))).all()
    for key in keys:
        run_dispatch(key)
    return True


def _retry_report(row):
    with transaction() as conn:
        item = store.get_dispatch(conn, row.org_id, row.dispatch_id)
        if item["source_kind"] != "request":
            return
        req, _ = _request(conn, _incident(conn, item), lock=True)
        if req:
            cards.save_review(conn, row.org_id, row.dispatch_id, CardDraft("director_report", "human", row.payload))
            _notify_followup(conn, req, cards.reviews(conn, row.org_id, row.dispatch_id))


def sweep(now, mode):
    """각 배정의 재전달 시각을 같은 잠금 아래 남긴다. 전송 실패도 다음 회차에 인계한다."""
    from app.core.jobs import isolated_step, publish

    pending = []
    with transaction() as conn:
        reports = conn.execute(text("""
            SELECT r.org_id,r.dispatch_id,r.payload FROM agent_reviews r
            WHERE kind='director_report' AND purpose='human' AND status='unassigned' AND card_id IS NULL
              AND EXISTS (SELECT FROM users WHERE org_id=r.org_id AND role='director' AND is_active)
            ORDER BY r.incident_id,r.dispatch_id
        """)).all()
    for row in reports:
        isolated_step("director_report", lambda: _retry_report(row))
    with transaction() as conn:
        args = dict(kinds=list(SOURCES), rechecks=list(_RECHECK_SOURCES), now=now, before=now - INTERVAL)
        for org in conn.scalars(text("""
            SELECT DISTINCT org_id FROM agent_dispatch WHERE source_kind=ANY(:kinds)
              AND status='open' AND lease_until<=:now ORDER BY org_id
        """), args):
            store.recover_expired(conn, org, now)
        for row in conn.execute(text("""
            SELECT * FROM agent_dispatch WHERE status='open'
              AND (source_kind=ANY(:kinds) OR (source_kind=ANY(:rechecks) AND seq IS NOT NULL AND attempt>1))
              AND lease_until IS NULL AND (created_at<=:before OR source_kind<>'request' OR attempt>1)
            ORDER BY id FOR UPDATE SKIP LOCKED
        """), args).mappings():
            key, org = row["id"], row["org_id"]
            last = conn.scalar(text("""
                SELECT max((detail->>'requeued_at')::timestamptz) FROM events
                WHERE org_id=:org AND action='agent_requeued' AND detail->>'dispatch_id'=:key
                  AND coalesce(detail->>'attempt','0')=:attempt
            """), dict(org=org, key=str(key), attempt=str(row["attempt"])))
            if last and last > args["before"]:
                continue
            if not last:
                rid = row["source_id"] if row["source_kind"] == "request" else None
                record(conn, {"org_id": org, "id": rid}, "agent_requeued", dispatch_id=str(key),
                       trace_id=row["trace_id"], attempt=row["attempt"], requeued_at=now.isoformat())
            pending.append((key, bool(last)))
    for key, exhausted in pending:
        if mode == "worker" and not exhausted:
            publish("agent_dispatch", key)
        else:
            isolated_step("agent_dispatch", lambda: run_dispatch(key, handoff=exhausted))
    return len(pending)
