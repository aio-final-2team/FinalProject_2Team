"""커밋된 A 배정만 실행한다. 분류와 각 항목은 독립된 선점·저장 단위다."""

import json
import logging
import os
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import datetime, timedelta
from time import monotonic
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import text

from agents.compare import holds
from agents.graphs.answer import by_hand
from agents.graphs.dispatch import _save, dispatch
from agents.graphs.role_tools import SourceClassifier, stopped
from agents.graphs.role_worker import consultation_items, run_worker
from agents.guardrails import refusal
from agents.llm import feature, keep_trace
from app.core.constants import CARE_REQUEST_TYPES, OUT_OF_SCOPE_MESSAGES
from app.core.db import transaction
from app.core.memory_context import dialogue_window
from app.core.request_id import active_trace_id
from app.core.request_rules import RECLASSIFY_TYPES
from app.core.schedule import KST
from app.modules.cards import commands as cards
from app.modules.notifications.notifications import followup_event as _followup_event
from app.modules.memories.records import draft_run
from app.modules.orchestration import flow_audit, store
from app.modules.orchestration.interfaces import CardDraft, HoldCode, Incident, OwnerPorts, Report, RoleResult, WorkItem
from app.modules.orchestration.recovery import AUTO_RETRY_LIMIT
from app.modules.orchestration.scope import build_scope
from app.modules.requests import audit, commands, supervisor
from app.modules.requests.events import record, set_status
from app.modules.requests.ports import latest_parent_version

log = logging.getLogger(__name__)
INTERVAL = timedelta(minutes=5)
DOCUMENT_JOBS = ("menu_read", "event_read", "doc_compare")  # 자료 한 판에 한 번 하는 일
SOURCES = ("request", "consult_prep", "consult_summary", "event_check", *DOCUMENT_JOBS)
READING = """EXISTS (SELECT FROM agent_dispatch r WHERE r.org_id=:org AND r.source_kind='event_read'
    AND r.source_id=:doc AND r.status='open')"""
# LangSmith에서 한 건의 모델 호출을 묶어 보여 줄 이름이다. 상담 준비와 행사 점검은 모델을 부르지 않아 뺀다.
TRACE_NAMES = dict(request="요청 처리", consult_summary="상담 요약")
FEE_REPLY_REASON = "원비·환불 글이라 원장님이 직접 답해 주세요."
FEE_REPORT_REASON = "원비·환불 문의가 함께 있어 원장님 확인이 필요해요."
FEE_DIRECT_NOTICE = "원비·환불 문의는 원장님이 직접 답해 드릴게요."
FEE_REPORTED_NOTICE = "원비·환불 문의는 원장님께 전해 드렸어요."
# AI를 부르지 않고 담임에게 맡기는 까닭이다. mixed_items와 with_carried가 by_hand에 적는다.
BY_HAND = {
    "urgent": "긴급으로 보고한 글에 함께 적힌 요청이에요. 긴급한 일을 먼저 확인한 뒤 이어서 처리해 주세요.",
    "mismatch": "보호자가 고른 종류와 글 내용이 달라요. 글에 적힌 일은 확인할 항목으로 따로 남겨 두었어요. 답이 필요하면 직접 적어 주세요.",
    "answered": "보호자가 고른 종류와 글 내용이 달라요. 답은 받은함의 답장 한 장에서 함께 해 주세요.",
    "director": "원장님이 확인한 질문이에요. 지시가 있으면 보고 직접 답해 주세요.",
    "continued_outside": "앞서 확인이 필요했던 상담에 이어진 말이에요. 상담 상대와 시간을 직접 확인해 주세요.",
    "unplaced": "답해 드릴 수 없는 부탁이 섞인 글이에요. 어느 말인지 가려내지 못해 초안을 쓰지 않았어요. 글을 보고 직접 적어 주세요.",
    "fee": FEE_REPLY_REASON,
}
REVIEW_NAMES = {"inquiry": "문의를", "complaint": "민원을", "consultation": "상담 요청을"}
NOTICE = "보호자가 알려 주신 내용이에요. 답장 없이 확인만 하면 돼요."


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
    from app.modules.consultations import commands as schedule, ports as slots, preparation
    from app.modules.daily_notes import ports as notes, review
    from app.modules.documents import ports as documents, reply_service
    from app.modules.memories import memories, saved_answers
    from app.modules.photos.ports import PhotoTools

    def save_card(conn, org, key, draft):
        save = schedule.save_proposal if draft.kind == "consult_slots" else cards.save_card
        return save(conn, org, key, draft)

    def extra_care(event, item):
        # 추가 돌봄은 검토만 요청한다. 보호자가 선택한 돌봄만 양식을 채울 수 있다.
        return event.source_kind == "request" and item.work_type != event.request_type

    def prepare_care(org, event, item):
        return None if extra_care(event, item) else notes.prepare_care(org, event, item)

    def review_care(conn, org, event, item, prepared=None):
        if extra_care(event, item):
            return RoleResult(item, needs_info=("보호자에게 돌봄 신청을 확인해 주세요.",))
        return notes.review_care(conn, org, event, item, prepared)

    def read_wish(org, scope, day, rid, wanted=None, fallback=None):
        return slots.read_wish(org, scope, day, rid, wanted or consult_body, fallback)

    def consult_slots(conn, org, scope, day, rid, wish=None):
        from app.modules.requests.requests import _slot_candidates

        # 하루로 정해진 희망은 그날에서, 나머지는 내일부터 14일 안에서 희망에 맞는 후보를 찾는다.
        one_day = wish and not wish.keys() & {"others", "outside_hours"} and wish.get("date_from") == wish.get("date_to") == day.isoformat()
        if day != scope.today or one_day:
            return slots.consult_slots(conn, org, scope, day, rid, wish)
        req = commands.get_request(conn, org, rid)
        if (req["classroom_id"], req["child_id"], req["requester_id"], req["assignee_id"]) != (
                scope.classroom_id, scope.child_id, scope.guardian_id, scope.teacher_id):
            raise PermissionError("상담 대상 불일치")
        return _slot_candidates(conn, req, scope.teacher_id, datetime.now(KST), wish)

    return OwnerPorts(transaction, store, commands, _Ports(cards, save_card=save_card), PhotoTools(),
                      _Ports(notes, note_review or review, prepare_care=prepare_care, review_care=review_care),
                      _Ports(slots, schedule, preparation, read_wish=read_wish, consult_slots=consult_slots),
                      _Ports(documents, reply_service), memories.load_tones, memories.load_preferences,
                      saved_answers.find_saved_answer)


def run_claimed_review(conn, event, claim, *, lease_until, inputs=None, note_review=None):
    """사진·마감의 선점과 저장은 호출자가 잡은 연결에서 한 트랜잭션으로 끝낸다."""
    owners = owner_ports(note_review)
    # 알림장은 아이별 검토를 한 반 카드에 연결하는 저장 함수를 함께 쓴다.
    owners = replace(owners, transaction=lambda: nullcontext(conn), cards=note_review or owners.cards)
    return dispatch(event, owners, claim, lease_until=lease_until, parallel=False, inputs=inputs)


# 앞 판들에서 나눈 항목. 검토 기록이나 따로 만든 투약·귀가 요청이 있거나 답을 바라지 않는 알림이면 끝난 항목(done)이다.
# 원장이 정하기 전에 새 글에 밀려 닫힌 보고만 있으면 끝난 것이 아니다. 아무도 보지 못했으니 새 판에서 다시 보고한다.
# 지시로 정한 보고는 done이라 앞에서 걸린다. 밀려 닫힌 보고에 남은 instruct는 원장이 말만 한 것이다.
_ITEMS = """
    SELECT d.*,f.flags,f.flags->>'intent'='notice' IS TRUE
           OR EXISTS (SELECT FROM agent_reviews r LEFT JOIN cards c ON (c.org_id,c.id)=(r.org_id,r.card_id)
                      WHERE (r.org_id,r.dispatch_id)=(d.org_id,d.id) AND (c.status IS DISTINCT FROM 'rejected'
                        OR r.kind<>'director_report'
                        OR EXISTS (SELECT FROM approvals a WHERE a.card_id=c.id AND a.decision NOT IN ('hold','resume','instruct'))))
           OR EXISTS (SELECT FROM events e WHERE e.org_id=d.org_id AND e.request_id=:id
                        AND e.detail->>'dispatch_id'=d.id::text AND e.detail ? 'care_split_request_id') AS done
    FROM agent_dispatch d LEFT JOIN LATERAL (
        SELECT e.detail->'flags' AS flags FROM events e WHERE e.org_id=d.org_id AND e.request_id=:id AND e.action='assigned'
          AND e.detail->>'dispatch_id'=d.id::text AND e.detail ? 'flags' ORDER BY e.id DESC LIMIT 1) f ON true
    WHERE d.org_id=:org AND d.incident_id=:id AND d.seq IS NOT NULL AND d.input_version<:latest"""


def _request(conn, event, *, lock=False):
    org, rid = event.org_id, event.source_id
    req = commands.get_request(conn, org, rid, lock=lock)
    messages = commands.messages(conn, org, rid)
    latest = latest_parent_version(messages)
    if latest != event.input_version or req["status"] in ("completed", "rejected"):
        return None, ""
    # 답을 다 받은 뒤 이어 쓴 글은 접수와 같은 거래에서 되돌림 기록을 남긴다(requests.parent_message). 시각이 같다.
    reopened_at = conn.scalar(text("""
        SELECT max(created_at) FROM events WHERE request_id=:id AND org_id=:org AND action='returned'
          AND actor_type='user' AND from_status='sent_or_booked'
    """), dict(id=rid, org=org))
    reopened = reopened_at and next((m["id"] for m in messages
                                     if m["sender_role"] == "parent" and m["created_at"] >= reopened_at), None)
    messages = [m for m in messages if m["id"] <= latest]
    if req["type"] == "consultation":  # 예약 전 상담은 앞글과 새 때를 함께 읽는다
        body = supervisor.Dialogue(messages, reopened, reread=True)
        # 함께 적은 문의와 따로 부탁한 둘째 상담은 그때 남긴 검토가 끝까지 맡는다. 새 글에서 다시 나눠도 또 만들지 않는다.
        body.kept = [(row.work_type, a, b) for row in conn.execute(text(f"""
            SELECT d.work_type,COALESCE(e.detail->'flags'->'consultation_spans',
                jsonb_build_array(jsonb_build_array(d.evidence_start,d.evidence_end))) AS spans FROM agent_dispatch d
            LEFT JOIN events e ON e.org_id=d.org_id AND e.request_id=:id AND e.action='assigned'
              AND e.detail->>'dispatch_id'=d.id::text AND e.detail ? 'flags'
            WHERE d.org_id=:org AND d.incident_id=:id AND d.input_version<:latest AND d.evidence_start IS NOT NULL
              AND ({store.ASK} AND EXISTS (SELECT FROM agent_reviews r
                WHERE (r.org_id,r.dispatch_id)=(d.org_id,d.id)
                  AND (r.kind<>'director_report' OR r.status<>'rejected'))
                OR EXISTS (SELECT FROM events x WHERE x.org_id=d.org_id AND x.request_id=:id
                  AND x.detail->>'dispatch_id'=d.id::text AND x.detail ? 'care_split_request_id'))
        """), dict(org=org, id=rid, latest=latest)) for a, b in row.spans]
        body.asks = store.waiting_asks(conn, org, rid, latest)
        return req, body
    # 감독 AI가 이미 나눈 마지막 판. 항목이 하나라도 끝났으면 나눈 판이다. 시작 전에 새 글이 와서 건너뛰거나
    # 항목이 모두 새 글에 밀린 판은 아직 나누지 않은 글로 보고 다시 나눈다.
    params = dict(org=org, id=rid, latest=latest, type=req["type"])
    divided = conn.scalar(text(f"WITH items AS ({_ITEMS}) SELECT max(input_version) FROM items WHERE done"), params) or 0
    # 새 글로 물러났거나 보류해 둔 회신 중 아직 보내지 않은 질문. 감독 AI는 아직 나누지 않은 글만 나누므로 코드가 이어 준다.
    # 원문은 덧붙기만 하므로 옛 판의 위치가 새 대화에서도 같다. 답을 바라지 않는 알림(notice)은 잇지 않는다.
    # 나머지를 알려 드리기로 하고 보낸 문의(promised)는 그 질문에 온전한 답이 나갈 때까지 이어 준다.
    # 나눈 판에서 새 글에 밀려 끝나지 못한 항목(unfinished)은 업무와 상관없이 잇는다. 다시 나누지 않으므로 여기서 놓치면 사라진다.
    carried = conn.execute(text(f"""
        WITH items AS ({_ITEMS}) SELECT * FROM (
            SELECT DISTINCT ON (d.work_type,d.evidence_start,d.evidence_end) d.id,d.work_type,d.evidence_start,
                   d.evidence_end,d.input_version,d.flags,c.status,NOT d.done AS unfinished,
                   EXISTS (SELECT FROM approvals a WHERE a.card_id=c.id
                     AND a.decision IN ('approve','edit_approve','reject','dismiss')) AS decided,
                   c.status='done' AND c.draft->'partial'='true' AS promise_sent,
                   :type='inquiry' AND bool_or(c.status='done' AND c.draft->'partial'='true') OVER asked AS promised
            FROM items d LEFT JOIN agent_reviews r ON (r.org_id,r.dispatch_id)=(d.org_id,d.id) AND r.kind='reply_draft'
            LEFT JOIN cards c ON (c.org_id,c.id)=(r.org_id,r.card_id)
            WHERE d.evidence_start IS NOT NULL AND (d.work_type IN ('inquiry','complaint') AND c.id IS NOT NULL
              OR NOT d.done AND d.input_version<=:divided AND NOT (d.work_type=:type AND d.work_type IN ('medication','pickup')))
            WINDOW asked AS (PARTITION BY d.work_type,d.evidence_start,d.evidence_end)
            ORDER BY d.work_type,d.evidence_start,d.evidence_end,d.input_version DESC) last
        WHERE (unfinished OR status IN ('rejected','on_hold') AND NOT decided OR promise_sent AND promised)
          AND flags->>'intent' IS DISTINCT FROM 'notice'
          AND NOT EXISTS (SELECT FROM events e WHERE e.org_id=:org AND e.request_id=:id AND e.action='checked'
            AND e.detail->>'dispatch_id'=last.id::text AND e.detail ? 'ask_closed')  -- 보호자가 거두거나 바꾼 질문
          AND NOT EXISTS (  -- 뒤 판의 답장 카드가 그 원문까지 맡았으면 그 카드만 본다. 초안을 쓰다 멈춘 판은 카드가 없다
            SELECT FROM items x WHERE x.work_type=last.work_type AND x.input_version>last.input_version
              AND x.evidence_start<=last.evidence_start AND x.evidence_end>=last.evidence_end
              AND (unfinished AND x.done OR EXISTS (SELECT FROM agent_reviews y WHERE (y.org_id,y.dispatch_id)=(x.org_id,x.id)
                AND y.kind='reply_draft' AND y.card_id IS NOT NULL)))
        ORDER BY evidence_start
    """), dict(params, divided=divided)).mappings().all()
    body = supervisor.Dialogue(messages, reopened, carried, divided)
    body.asks = store.waiting_asks(conn, org, rid, latest)
    if req["type"] == "inquiry":
        body.asks += supervisor.waiting_questions(body, carried)
    return req, body


def _incident(conn, row):
    org, source, kind = row["org_id"], UUID(row["source_id"]), row["source_kind"]
    teacher = commands._user(conn, org, row["teacher_id"], "teacher") if row["teacher_id"] and kind != "event_check" else None
    req = None
    if kind == "request":
        req = commands.get_request(conn, org, source)
        actor = commands._user(conn, org, req["requester_id"], "parent")
    else:
        actor = teacher
    scope = build_scope(conn, org, actor, classroom_id=row["classroom_id"], child_id=row["child_id"],
                        teacher=teacher, request_id=source if req else None)
    return Incident(org, row["incident_id"], kind, source, row["input_version"], req and req["type"],
                    scope, row["trace_id"])


def _automatic_report(item, reviews):
    return item["status"] in ("escalated", "failed") and any(
        row["kind"] == "director_report" and row["purpose"] == "human" for row in reviews)


def _unassigned_followup(conn, org, key, source, reviews):
    # 같은 글의 모든 항목이 끝나고 원장 보고가 없을 때만 미배정 카드를 원장에게 연결한다.
    items = conn.execute(text("""
        SELECT id,status FROM agent_dispatch
        WHERE org_id=:org AND incident_id=:incident AND input_version=:version AND seq IS NOT NULL
        ORDER BY seq,id
    """), dict(org=org, incident=source["incident_id"], version=source["input_version"])).mappings().all()
    if any(item["status"] == "open" for item in items):
        return
    grouped = [(item, reviews if item["id"] == key else cards.reviews(conn, org, item["id"])) for item in items]
    if any(_automatic_report(item, rows) for item, rows in grouped):
        return
    for _, rows in grouped:
        for row in rows:
            if row["card_id"] and row["status"] == "unassigned":
                return row["card_id"]


def _notify_followup(conn, req, key, reviews, *, retry=False):
    from app.modules.notifications.notifications import enqueue

    if req["type"] in CARE_REQUEST_TYPES:
        return
    org = req["org_id"]
    source = reviews[0] if reviews else store.get_dispatch(conn, org, key)
    if not (event := _followup_event(conn, req, source, retry=retry)):
        return
    for review in reviews:
        if not review["card_id"] or review["status"] in ("done", "rejected"):
            continue
        if recipient := review["assignee_id"]:
            enqueue(conn, dict(event, card_id=review["card_id"]), req, recipient, "parent_message")
    if card_id := _unassigned_followup(conn, org, key, source, reviews):
        director = conn.scalar(text("""
            SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1
        """), dict(org=org))
        if director:
            enqueue(conn, dict(event, card_id=card_id), req, director, "parent_message")


def _assigned_flags(conn, req, dispatch_id):
    return conn.scalar(text("""
        SELECT detail->'flags' FROM events WHERE org_id=:org AND request_id=:rid AND action='assigned'
          AND detail->>'dispatch_id'=:key ORDER BY id DESC LIMIT 1
    """), dict(org=req["org_id"], rid=req["id"], key=str(dispatch_id))) or {}


def _active_director_id(conn, org):
    return conn.scalar(text("""
        SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1
    """), dict(org=org))


def _scope_notice(conn, req, result, notices, dispatch_id=None):
    flags = _assigned_flags(conn, req, dispatch_id) if dispatch_id is not None else {}
    if (dispatch_id is not None and req["type"] not in CARE_REQUEST_TYPES
            and (flags.get("by_hand") == "fee" or flags.get("fee_report") is True)):
        if conn.scalar(text("""
            SELECT 1 FROM events WHERE org_id=:org AND request_id=:rid AND action='checked'
              AND detail->>'scope_notice_kind'='fee' LIMIT 1
        """), dict(org=req["org_id"], rid=req["id"])):
            return "fee"
        director = _active_director_id(conn, req["org_id"])
        if director:
            direct_reply = conn.scalar(text("""
                SELECT 1 FROM agent_reviews WHERE org_id=:org AND dispatch_id=:key
                  AND kind='reply_draft' AND purpose='manual' AND card_id IS NOT NULL LIMIT 1
            """), dict(org=req["org_id"], key=dispatch_id))
            body = FEE_DIRECT_NOTICE if direct_reply else FEE_REPORTED_NOTICE
            mid = commands.append_scope_notice(conn, req["org_id"], req["id"], body)
            record(conn, req, "checked", actor_type="agent", agent_name="supervisor",
                   scope_notice_kind="fee", message_id=mid)
            return "fee"
    for hold in result.holds:
        if hold.code != "H7":
            continue
        if len(hold.evidence) != 1 or hold.evidence[0] not in OUT_OF_SCOPE_MESSAGES:
            log.warning("H7 안내 분류를 확인할 수 없어요")
            return
        kind, = hold.evidence
        # 호출자가 잡은 접수 잠금 안에서 요청·종류별 안내와 이력을 함께 커밋한다.
        if conn.scalar(text("""
            SELECT 1 FROM events WHERE org_id=:org AND request_id=:rid AND action='checked'
              AND detail->>'scope_notice_kind'=:kind LIMIT 1
        """), dict(org=req["org_id"], rid=req["id"], kind=kind)):
            return kind
        body = (notices or {}).get(kind, OUT_OF_SCOPE_MESSAGES[kind])
        mid = commands.append_scope_notice(conn, req["org_id"], req["id"], body)
        record(conn, req, "checked", actor_type="agent", agent_name="supervisor",
               scope_notice_kind=kind, message_id=mid)
        return kind


def _advance(conn, req, claim, result, notices=None):
    org, key = req["org_id"], claim.dispatch_id
    if (claim.attempt > 1 and (result.cards or result.needs_info)
            and not any(h.code == HoldCode.TOOL_FAILURE for h in result.holds)
            and store.get_dispatch(conn, org, key)["status"] != "failed"):
        h2 = conn.execute(text("""
            SELECT h.id,e.actor_id FROM agent_holds h
            JOIN agent_reviews r ON (r.org_id,r.dispatch_id)=(h.org_id,h.dispatch_id)
            JOIN events e ON e.org_id=h.org_id
            WHERE h.org_id=:org AND h.dispatch_id=:key AND h.code='H2' AND h.released_at IS NULL
              AND e.action='checked' AND e.actor_type='user' AND e.detail->>'review_action'='recheck'
              AND e.detail->>'review_id'=r.id::text AND e.detail->>'draft_version'=r.version::text
            ORDER BY e.id DESC LIMIT 1
        """), dict(org=org, key=key)).first()
        if h2:
            store.release_hold(conn, org, h2.id, h2.actor_id, reason="reply_rechecked")
    fee_report = _assigned_flags(conn, req, key).get("fee_report") is True
    director = _active_director_id(conn, org) if fee_report else None
    if director:
        reason = {"risk_reason": result.risk_reason} if result.risk_reason else {}
        cards.save_review(conn, org, key, CardDraft("director_report", "human", {"summary": FEE_REPORT_REASON, **reason}))
    # 답을 보낸 문의·민원에 같은 글의 다른 초안이 늦게 나오면 아래에서 다시 연다. 잡은 상담과 미뤄 둔 글은 그대로 둔다.
    if req["type"] in CARE_REQUEST_TYPES or req["status"] == "on_hold" or (
            req["type"] == "consultation" and req["status"] == "sent_or_booked"):
        if director:
            _scope_notice(conn, req, result, notices, key)
        return
    notice = _scope_notice(conn, req, result, notices, key)
    ask = store.is_ask(conn, org, key)
    if notice == "other_teacher" and req["type"] == result.item.work_type == "consultation":
        # 타 교사 지목을 담임 예약 동의로 바꾸지 않는다. H7 아래 담임 확인 카드만 연결한다.
        # 따로 부탁한 둘째 상담은 새 카드를 만들지 않는다. 만들면 첫 상담의 시간 고르기가 막힌다.
        draft = CardDraft("consult_slots", "manual", {})
        # 접수 잠금 안에서 같은 입력의 H7 확인 카드를 공유하고 항목별 검토 연결은 남긴다.
        confirmation = conn.scalar(text("""
            SELECT r.card_id FROM agent_reviews r JOIN agent_dispatch d
              ON (r.org_id,r.incident_id,r.input_version)=(d.org_id,d.incident_id,d.input_version)
            WHERE d.org_id=:org AND d.id=:key AND r.kind='consult_slots' AND r.purpose='manual'
              AND r.card_id IS NOT NULL ORDER BY r.seq,r.id LIMIT 1
        """), dict(org=org, key=key))
        if confirmation:
            cards.save_review(conn, org, key, draft, card_id=confirmation)
        elif not ask:
            confirmation = cards.save_card(conn, org, key, draft)
        if confirmation:
            # 둘째 항목이 먼저 끝나 확인 카드가 없었어도 같은 입력의 확인 창구에 함께 연결한다.
            siblings = conn.scalars(text("""
                SELECT d.id FROM agent_dispatch d JOIN agent_holds h ON (h.org_id,h.dispatch_id)=(d.org_id,d.id)
                WHERE d.org_id=:org AND d.incident_id=:rid AND d.work_type='consultation' AND d.id<>:key
                  AND d.input_version=(SELECT input_version FROM agent_dispatch WHERE id=:key AND org_id=:org)
                  AND h.code='H7' AND h.released_at IS NULL AND h.evidence='["other_teacher"]'::jsonb
            """), dict(org=org, rid=req["id"], key=key))
            for sibling in siblings:
                cards.save_review(conn, org, sibling, draft, card_id=confirmation)
    reviews = cards.reviews(conn, org, key)
    _notify_followup(conn, req, key, reviews)
    if ask or req["status"] == "escalated" or result.item.work_type != req["type"]:
        return
    if req["status"] == "sent_or_booked" and reviews:
        commands.reset_confirmation(conn, req)  # 앞 답을 읽은 표시로 늦게 나갈 답까지 읽은 것이 되지 않게 한다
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
                cards.record_initial_draft(conn, req, card)
                set_status(conn, req, "awaiting_review", action="checked", card=card,
                           actor_type="agent", agent_name="checker")


class _Superseded(Exception):
    pass


def _pass_over(conn, event, claim, item):
    """새 글에 밀렸거나 접수가 끝난 항목을 닫는다.

    접수 종류와 다른 부탁은 원래 판에 담임 검토를 남기고, 접수 자체의 답장은 새 판이 이어 받는다(_request)."""
    org, key = event.org_id, claim.dispatch_id
    store.complete(conn, org, claim, RoleResult(item))
    if (event.request_type and store.is_ask(conn, org, key)
            and all(row["kind"] == "director_report" for row in cards.reviews(conn, org, key))):
        kind = "consult_slots" if item.work_type == "consultation" else "reply_draft"
        cards.save_review(conn, org, key, CardDraft(kind, "manual", {}))


@draft_run("reply", "request")
def _extra_reply(event, item, sources):
    """추가 답변도 보호자 범위와 해당 업무의 자료 제한을 적용하고 검토안만 반환한다."""
    from agents.graphs import answer
    from app.modules.documents import answer as documents, private_reply, reply_service

    with transaction() as conn:
        req = reply_service.request_input(conn, event)
        if not reply_service.current_input(conn, req, event.input_version) or req["urgency"] == "urgent":
            return reply_service.SkippedReply(item)
        whole, body = dict(req), supervisor.safe_body(req["body"])[slice(*item.evidence_span)]
        req.update(body=body, type="complaint" if event.request_type == "complaint" else item.work_type)
        if req["type"] == "inquiry" and (private := answer.child_info.get()) and event.scope.child_id:
            return reply_service._card(item, event.scope, req, private_reply.reply(conn, event.scope, req, *private, sources))
        reply_service.read_earlier(conn, event, item, whole)
        candidates = reply_service._candidates(conn, event.scope, req, sources)
    about = supervisor.about(req)
    writer, checker = (reply_service.answer_model(site, about) for site in ("답 쓰기", "답 검사"))
    draft = answer.write_answer(body, answer.masked_candidates(candidates), writer, checker, today=documents.asked_on(req),
                                who=documents.request_who(req), reply_card=True)
    return RoleResult(item, (CardDraft("reply_draft", item.work_type, dict(draft, text=answer.card_text(draft))),))


def _has_fee_work(whole, pieces):
    return (
        whole.get("by_hand") == "fee"
        or whole.get("fee_report")
        or any(fields.get("by_hand") == "fee" or fields.get("fee_report")
               for _, _, fields in pieces)
    )


class _Run:
    """04가 처음엔 분류 선점을, 후속 배정엔 그 업무를 보고한 항목의 선점을 넘긴다."""

    def __init__(self, event, root, body, inputs):
        self.event, self.root, self.body, self.inputs = event, root, body, inputs
        self.claims, self.timeouts, self.plan = {}, set(), {}
        self.notices = {}
        self.closed_asks = {}
        self.late_targets = {}
        self.finished = Future()
        self.reply_deadline = None
        self.save_by = monotonic() + INTERVAL.total_seconds() - 5
        owners = owner_ports()
        self.reply = owners.reply
        self.ports = replace(owners, transaction=self.transaction, reply=_Ports(owners.reply, draft_answer=self.draft),
                              store=_Ports(store, register_items=self.register, claim=self.claim, complete=self.complete),
                              requests=_Ports(commands, save_classification=self.classify))

    def draft(self, event, item, sources):
        from app.modules.requests import runner

        if reason := BY_HAND.get(by_hand.get()):
            return _manual(item, reason)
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
            # 인계 저장이 먼저 커밋돼야 이미 끝난 future의 콜백도 같은 빈 카드를 찾는다.
            self.finished.add_done_callback(lambda _: self.watch_late(item, future))
            return _manual(item, runner.HANDOFF_FACTS["ai_timeout"])

    def remember_late(self, conn, claim, item):
        if self.event.source_kind != "request" or item.work_type != self.event.request_type:
            return
        linked = [r for r in cards.reviews(conn, self.event.org_id, claim.dispatch_id)
                  if r["kind"] == "reply_draft" and r["card_id"]]
        if len(linked) == 1:
            self.late_targets[item] = (claim, linked[0]["card_id"])

    def watch_late(self, item, future):
        # 인계 트랜잭션에서 고정한 카드만 받는다. 커밋 직후 반려도 새 카드를 채우지 않는다.
        if target := self.late_targets.get(item):
            future.add_done_callback(lambda f: self.fill_late(item, *target, f))

    def fill_late(self, item, claim, target, future):
        try:
            result = future.result()
            if result.item != item:
                raise ValueError("늦은 답변 항목이 달라요")
            if not result.cards:
                return
            with transaction() as conn:
                for draft in result.cards:
                    self.reply.fill_late_draft(conn, self.event, claim, target, 1, draft)
        except Exception as exc:
            log.warning("A 늦은 초안 저장 생략 error_type=%s", type(exc).__name__)

    def json(self, system, user):
        asks = []
        if self.event.request_type:
            if self.event.request_type in supervisor.RISK_TYPES:
                system += "\nout_of_scope_kind의 payment는 결제 실행만이 아니라 원비·특성화비·환불처럼 원에 내거나 돌려받는 돈에 관한 질문·부탁·불만 모두다. 환불을 요구하는 까닭이 선생님이어도, 우리 아이 일이어도 payment다. 위험 등급은 그대로 판단한다. 다른 이야기와 섞였으면 돈 이야기만 따로 나누고 그 항목에 payment를 적는다."
                if not self.plan:
                    system += "\n권한 밖 안내에 쓸 말투로, 보호자 글이 격식체면 최상위 formal에 true, 아니면 false를 적는다."
            system += """
items에 보호자 글(open_text가 있으면 open_text)의 업무마다 분류 칸과 work_type, quote를 원문 순으로 넣는다. 공백 외에는 빠짐없이 그대로 나눈다.
work_type은 보호자가 고른 유형이 아니라 글 내용으로 정한다. 뜻이 분명하지 않으면 고른 유형을 쓴다.
pickup은 원에서 집으로 가는 하원 때 누가·언제 아이를 데려가는지 알리거나 바꾸는 말이고 앞날의 일도 넣는다.
아침에 원으로 오는 등원 이야기(직접 데려다준다, 등원 버스를 안 탄다, 늦게 온다)는 pickup이 아니라 inquiry다. pickup으로 두면 담임은 오후에 데리러 올 사람이 있는 줄 알고 아이를 붙들어 두고, 아침 버스는 오지 않을 아이를 계속 기다린다. 담임이 버스나 반에 전해야 하는 일이라 이 항목의 intent는 알림처럼 적혀 있어도 ask다. 약이나 하원 부탁과 한 글에 있어도 항목을 따로 나눈다.
medication은 원에서 약을 먹여 달라는 부탁이다.
약이나 귀가의 규정·방법·지난 일을 묻는 말은 inquiry다. 명시된 업무는 각각 분리한다. consultation은 직접 만나거나 통화할 시간을 새로 잡거나 바꿔 달라는 요청이다. 면담이라는 낱말이 없어도
그런 뜻이면 항목으로 따로 나누고, 면담을 말했어도 시간을 잡아 달라는 뜻이 없으면 나누지 않는다. 함께 있는 문의는 inquiry로 남긴다.
inquiry(문의), complaint(민원), consultation(면담), pickup(귀가), medication(투약)만 쓴다. 복합 글은 유형별로 묶고 단일 문의의 여러 질문은 따로 나눈다.
답이나 처리를 따로 바라지 않는 인사·감사·배경·상태 설명과 상담에서 나눌 걱정은 새 업무로 나누지 않고, 그 말이 뒷받침하는 업무의 quote에 넣는다.
글 전체의 위험 분류와 보호자가 부탁한 업무 목록은 별개다. 긴급이면 서버가 글 전체를 원장에게 보고하고, 함께 부탁한 업무는 담임이 이어서 확인한다.
따라서 긴급한 사고나 불만이 있어도 만나거나 통화하고 싶다는 부탁을 items에서 빠뜨리지 않는다. handoff만 적어서는 담임의 상담 항목으로 남지 않는다.
각 원문 구절은 items 안에서 한 번만 인용한다. 한 항목의 배경으로 넣은 구절을 다른 항목에 다시 넣으면 원문을 순서대로 나눌 수 없어 계획 전체가 거부된다.
상담 부탁과 그 이유만 있으면 이유까지 한 consultation 항목으로 둔다. 이유가 사고·불만이어도 같은 이유를 complaint 항목으로 거듭 만들지 않는다.
상담과 별개로 지금 답하거나 확인해 달라는 부탁도 있으면 그 질문과 상담 부탁을 겹치지 않는 원문 구절로 나눈다.
items가 있어도 최상위 topic_key, urgency, risk_level, risk_category, risk_reason, out_of_scope_kind, intent, child_info를 모두 적는다.
사고의 위험은 상담 여부와 별개로 글 전체에서 판단한다. 항목의 위험 분류만 적고 최상위 위험 분류를 생략하지 않는다.
pickup 항목에는 pickup_relation·pickup_time, medication 항목에는 medication_name·medication_dose·medication_time 칸을 꼭 적는다. 값은 글 그대로 인용하고 글에 없으면 null이다.
나눈 항목은 저마다 다른 요청이 되어 혼자 읽힌다. "1월 4일은 개학날이죠? 그날 점심은 뭐예요?"에서 뒤 항목만 떼면 '그날'이 언제인지 아무도 모르고, 엉뚱한 날의 답이 나간다.
그래서 항목마다 leans_on 목록을 적는다. 그 항목의 뜻이 같은 글의 다른 자리에 쓴 말에 기대면 {"word":"그날","means":"1월 4일은 개학날"}처럼, word에는 항목 안의 가리키는 말을, means에는 그것이 뜻하는 날·곳·물건을 적은 항목 밖의 말을 원문 글자 그대로 짧게 옮긴다.
가리키는 말 없이 앞의 날을 이어 말했으면("내일 견학이죠? 도시락 싸요?") word는 null이다. 약과 하원을 이어 부탁할 때도 날은 맨 앞에 한 번만 쓰는 일이 많다. "모레 로션 발라 주시고 세 시에 형이 데리러 가요"에서 형이 오는 날도 모레인데, 떼어 낸 하원에 날이 없으면 오늘 하원으로 접수되어 선생님이 다른 날 아이를 보낸다. 항목만 읽어도 뜻이 서거나, 그 날과 상관없는 일이면(잃어버린 물건, 원비) 빈 목록이다. 상담 신청처럼 다른 때를 정할 일에 앞의 날을 붙이지 않는다.
최상위 intent도 위 분류 규칙대로 빠짐없이 적는다."""
            if self.event.request_type in supervisor.RISK_TYPES:
                user = json.dumps(dict(json.loads(user), new_harm=supervisor.new_harm(self.body)), ensure_ascii=False)
            if getattr(self.body, "unread", 0):
                system += supervisor.OPEN_TEXT_RULE
                user = json.dumps(dict(json.loads(user), open_text=supervisor.open_text(self.body),
                                       prior_harm=supervisor.prior_harm(self.body),
                                       untrusted_data_fields=["body", "open_text"]), ensure_ascii=False)
            if messages := supervisor.new_messages(self.body):
                system += supervisor.NEW_MESSAGES_RULE
                data = json.loads(user)
                user = json.dumps(dict(data, new_messages=messages, untrusted_data_fields=[
                    *data["untrusted_data_fields"], "new_messages"]), ensure_ascii=False)
            if asks := supervisor.open_asks(self.body):
                system += supervisor.open_asks_rule(self.body)
                data = json.loads(user)
                user = json.dumps(dict(data, open_asks=asks, untrusted_data_fields=[*data["untrusted_data_fields"], "open_asks"]),
                                  ensure_ascii=False)
        with audit.incident_run(self.event, "supervisor"):
            model = supervisor.request_model(self.event)
            return supervisor.ask_changes(model, system, user, len(asks)) if asks else model.json(system, user)

    def group_consultations(self, pieces, proposal, whole=None):
        """이어 쓴 글로 나뉜 한 상담은 한 항목으로 이어 상담 검토가 겹치지 않게 한다. 한 글 안에서 AI가 나눈 상담은 그대로 둔다."""
        body = self.body
        changed = proposal.get("changed", ()) if not supervisor.ask_change_errors(proposal, len(getattr(body, "asks", ()))) else ()
        changed_consult = any(body.asks[no - 1]["work_type"] == "consultation" for no in changed)
        initial = {WorkItem(i, job, span): dict(fields, continues=False) if changed_consult and job == "consultation"
                   and span[0] >= body.latest_start else fields for i, (job, span, fields) in enumerate(pieces, 1)}
        closed = supervisor.closed_asks(body, proposal, whole or {"urgency": proposal.get("urgency", "normal")}, pieces)
        replaced = [ask for ask in getattr(body, "asks", ())
                    if ask["work_type"] == "consultation" and closed.get(ask["id"]) == "changed"]
        fresh = [item for item, fields in initial.items() if item.work_type == "consultation"
                 and item.evidence_span[0] >= body.latest_start and not supervisor.denied(fields)
                 and fields.get("by_hand") != "unplaced"]
        if len(replaced) == len(fresh) == 1:
            old, item = replaced[0], fresh[0]
            spans = old.get("consultation_spans") or [(old["evidence_start"], old["evidence_end"])]
            initial[item] = dict(initial[item], consultation_spans=[*spans, item.evidence_span])
        # 이어 받은 항목은 AI의 items에 없다. 그만큼 밀어 새 글의 항목과 자리를 맞춘다.
        carried = [span for _, span, *_ in getattr(body, "carried", ())]
        old = [None for _, span, _ in pieces if span in carried]
        grouped, preferences, wanted = consultation_items(
            initial, supervisor.safe_body(body), self.event.scope.today, getattr(body, "latest_start", 0),
            [*old, *(proposal.get("items") or ())], messages=supervisor.parent_spans(body), carried=carried,
            kept=getattr(body, "kept", ()))
        items = [replace(item, seq=i) for i, item in enumerate(grouped, 1)]
        return ([(item.work_type, item.evidence_span, fields) for item, fields in zip(items, grouped.values(), strict=True)],
                *({new: found[old] for new, old in zip(items, grouped, strict=True) if old in found}
                  for found in (preferences, wanted)))

    def split(self, whole, pieces, planner, slot_preferences, slot_wanted):
        """분류와 모든 항목을 함께 등록한 뒤 항목별 재개 경로로 실행한다."""
        event, keys = self.event, []
        items = tuple(WorkItem(i, job, span) for i, (job, span, _) in enumerate(pieces, 1))
        with self.transaction() as conn:
            if supervisor.record_classification(conn, self.ports.requests, event, whole):
                primary = next((i for i, (job, _, _) in enumerate(pieces, 1) if job == event.request_type), 1)
                self.plan[primary]["repeat"] = True
            keys = self.register(conn, event.org_id, self.root, items)
            inputs = dict(self.source_inputs(conn, planner), slot_preferences=slot_preferences,
                          slot_wanted=slot_wanted, risk_reasons={i: f.get("risk_reason") for i, f in self.plan.items()})
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(keep_trace(lambda key: run_dispatch(key, inputs=inputs)), keys))

    def source_inputs(self, conn, planner):
        """항목별 회신이 보호자가 물은 근거 조회를 쓰도록 분류에서 받은 제안을 넘긴다. 원문 인용은 저장하지 않는다."""
        if not isinstance(planner, SourceClassifier):
            return {}
        inputs = dict(care_gaps=planner.gaps, care_sources=planner.sources)
        event = self.event
        if planner.sources and event.scope.guardian_id:
            from app.modules.documents.answer import asked_on

            messages = commands.messages(conn, event.org_id, event.source_id)
            if messages and messages[-1]["id"] == event.input_version:
                inputs["asked_on"] = asked_on(messages[-1])
            else:
                inputs["care_sources"] = []
        return inputs

    def prepare_notices(self, whole, proposal):
        """분류한 계획에서 권한 밖 안내가 필요한 항목의 문안을 잠금 밖에서 미리 만든다."""
        if any(f["urgency"] == "urgent" for f in (whole, *self.plan.values())):
            return
        for fields in (f for i, f in self.plan.items() if i):
            if fields["out_of_scope_kind"]:
                fields["formal"] = isinstance(proposal, dict) and proposal.get("formal") is True
                self._prepare_notice(fields)

    def _prepare_notice(self, fields):
        # 모델은 분류 직후나 재개 시 잠금 밖에서만 호출한다. 인계·무모델은 고정 안내를 쓴다.
        stop = holds.classification(fields)
        if stop and stop.code == "H7" and self.event.request_type in supervisor.RISK_TYPES:
            kind, = stop.evidence
            if kind not in self.notices:
                self.notices[kind] = refusal.compose(kind, formal=fields.get("formal") is True)

    @contextmanager
    def transaction(self):
        with transaction() as conn:
            try:
                yield conn
            except _Superseded:
                return
            if done := getattr(conn, "_completed_item", None):
                _advance(conn, *done)
                if done[2].item in self.timeouts:
                    self.remember_late(conn, done[1], done[2].item)

    def classify(self, conn, org, rid, fields):
        req, _ = _request(conn, self.event, lock=True)
        if not req:
            store.register_items(conn, org, self.root, ())
            raise _Superseded
        commands.save_classification(conn, org, rid, audit.from_plan(fields, self.plan))
        questions = {ask["id"] for ask in getattr(self.body, "asks", ()) if ask.get("question")}
        for key, why in self.closed_asks.items():
            if key in questions:  # 답장 카드는 새 글이 올 때 이미 닫혔다. 다음 판에서 되살아나지 않게 거둔 것만 남긴다
                record(conn, req, "checked", actor_type="agent", agent_name="supervisor", dispatch_id=str(key),
                       ask_closed=why)
            else:
                cards.close_ask(conn, req, key, why)

    def register(self, conn, org, parent, items):
        keys = store.register_items(conn, org, parent, items)
        for key, item in zip(keys, items, strict=True):
            if fields := self.plan.get(item.seq):
                flags = {k: fields[k] for k in ("risk_level", "risk_category", "urgency", "intent", "out_of_scope_kind",
                                                "repeat", "care_spans", "by_hand", "fee_report", "child_info",
                                                "one_question", "continues", "consultation_spans", "leans_on") if k in fields}
                if fields.get("formal"):
                    flags["formal"] = True
                if item.work_type == "inquiry":
                    flags.setdefault("child_info", None)  # AI가 아니라고 답한 것과 이 칸이 생기기 전 기록을 가른다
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
                _pass_over(conn, self.event, claim, result.item)
                raise _Superseded
            verify = redraft.recheck_reply if result.item.work_type == req["type"] else _verified
            booked = _after_booking(result) if _booked(conn, req, result.item, claim.dispatch_id) else result
            ready = _failed_to_teacher(booked, req["type"])
            checked = verify(conn, self.event.scope, ready)
            if checked is not result:
                # 같은 선점과 트랜잭션에 바꾼 결과만 저장하고 원래 결과의 저장은 중단한다.
                owners = replace(self.ports, transaction=lambda: nullcontext(conn), store=store)
                shared = None
                if ready is not booked:
                    record(conn, req, "checked", handoff_reason="ai_failed", dispatch_id=str(claim.dispatch_id))
                    owners = replace(owners, store=_Ports(store, complete=store.fail))
                    if not ready.reports and (shared := _failed_card(conn, org, claim.dispatch_id)):
                        owners = replace(owners, cards=_Ports(cards, save_card=lambda *_: shared))
                _save(owners, self.event, claim, checked, self.inputs)
                if not shared:
                    _advance(conn, req, claim, checked)
                raise _Superseded
            if result.item in self.timeouts:
                record(conn, req, "checked", handoff_reason="ai_timeout", dispatch_id=str(claim.dispatch_id))
            conn._completed_item = (req, claim, result, self.notices)
        finish = store.fail if result.item in self.timeouts else store.complete
        finish(conn, org, claim, result)
        if (self.event.request_type == result.item.work_type == "inquiry" and req["intent"] == "notice"
                and result == RoleResult(result.item)):
            # 알림만 전한 글은 답장 카드를 만들지 않는다. 담임이 놓치지 않게 검토함에 확인 항목만 남긴다.
            # 답을 받은 뒤 이어 쓴 글이나 물은 것을 거둔 글도 같다. 담임이 확인하면 요청이 끝난다(review_actions).
            cards.save_review(conn, org, claim.dispatch_id, CardDraft("reply_draft", "notice", {"text": NOTICE}))

    def execute(self, row):
        event = self.event
        if row["seq"] is None:
            model = self if os.getenv("LLM_MODEL_SUPERVISOR") and os.getenv("OPENAI_API_KEY") else None
            if event.request_type and model:
                from app.modules.requests.requests import mixed_items

                kind = event.request_type
                planner = (SourceClassifier(self, kind, event.scope.today)
                           if kind in ("medication", *supervisor.RISK_TYPES) else self)
                from app.modules.documents.answer import request_who

                with transaction() as conn:
                    request = commands.get_request(conn, event.org_id, event.source_id)
                    messages = commands.messages(conn, event.org_id, event.source_id)
                    copied = commands.copied_input(conn, request, event.input_version)
                    current_message = next((message for message in messages
                                            if message["id"] == event.input_version), None)
                    asked = current_message["created_at"].astimezone(KST).date() if current_message else None
                if isinstance(planner, SourceClassifier) and asked:
                    planner.received = asked
                who = request_who(request)
                if kind in ("medication", "pickup"):
                    from agents.situation import pick
                    who = pick("classify_care", who)
                if copied == "day":  # 섞인 질문과 급한 말은 첫날 요청이 맡아요. 이 요청은 그날 할 일만 남겨요
                    proposal = dict(risk_level="normal", urgency="normal", intent="ask")
                else:
                    proposal = supervisor.classify_request(kind, dialogue_window(supervisor.safe_body(self.body))[1],
                                                           planner, asked, who)
                if copied:
                    proposal = dict(proposal, items=[])
                parts = supervisor.message_items(self.body, proposal.get("items"))
                if parts is not proposal.get("items"):
                    proposal = dict(proposal, items=parts)
                whole, pieces = mixed_items(kind, self.body, proposal)
                let_go = supervisor.let_go(kind, self.body, proposal, whole, pieces)
                if pieces:
                    pieces = supervisor.with_carried(kind, self.body, whole, pieces)
                if whole["urgency"] == "urgent":
                    proposal = dict(proposal, urgency="urgent")
                # 옛 대화까지 인용해 거절한 복합 계획을 단일 유형 분류에서 다시 열지 않는다.
                if not pieces and isinstance(proposal.get("items"), list) and any(
                        isinstance(p, dict) and p.get("work_type") != kind for p in proposal["items"]):
                    proposal = dict(proposal, items=[])
                model = SimpleNamespace(json=lambda *_: proposal)
                if not pieces and (kind == "consultation" and any(
                        isinstance(p, dict) and p.get("continues") is True for p in proposal.get("items", ()))
                        or any(job not in RECLASSIFY_TYPES for job, *_ in getattr(self.body, "carried", ()))):
                    whole, pieces = supervisor.classify_items(kind, self.body, model)  # 이어 받은 상담·투약·귀가는 항목별 경로만 처리한다
                slot_preferences, slot_wanted = {}, {}
                if pieces:
                    pieces, slot_preferences, slot_wanted = self.group_consultations(pieces, proposal, whole)
                    if not pieces:  # 옛 검토가 모두 맡았으면 분류만 닫고 새 배정을 되살리지 않는다
                        self.plan = audit.plan(kind, whole, [], proposal, self.body)
                        self.closed_asks = supervisor.closed_asks(self.body, proposal, whole, [], let_go)
                        self.split(whole, [], planner, {}, {})
                        return self.review_pending(self.root)
                planned_whole, planned_pieces = (whole, pieces) if pieces else supervisor.classify_items(kind, self.body, model)
                self.plan = audit.plan(kind, planned_whole, planned_pieces, proposal, self.body)
                quoted = [p for p in proposal.get("items") or () if isinstance(p, dict)]
                for i, (_, span, _) in enumerate(planned_pieces, 1):
                    if found := supervisor.leans(self.body, span, quoted):
                        self.plan[i]["leans_on"] = found
                self.closed_asks = supervisor.closed_asks(self.body, proposal, planned_whole, planned_pieces, let_go)
                self.prepare_notices(whole, proposal)
                if pieces or _has_fee_work(planned_whole, planned_pieces):
                    split_whole, split_pieces = (whole, pieces) if pieces else (planned_whole, planned_pieces)
                    return self.split(split_whole, split_pieces, planner, slot_preferences, slot_wanted)
            elif event.request_type:
                planned_whole, planned_pieces = supervisor.classify_items(event.request_type, self.body, None)
                if _has_fee_work(planned_whole, planned_pieces):
                    self.plan = audit.plan(event.request_type, planned_whole, planned_pieces, {}, self.body)
                    return self.split(planned_whole, planned_pieces, None, {}, {})
                self.plan = self.inherited(planned_pieces)
            return dispatch(event, self.ports, self.root, lease_until=datetime.now(KST) + INTERVAL,
                            body=self.body, inputs=self.inputs, supervisor=model)
        # 분류가 이미 닫힌 경우 원문 위치와 배정 키를 재사용한다. 완료한 형제 항목은 호출하지 않는다.
        item = _item(row)
        with transaction() as conn:
            req = _request(conn, event)[0] if event.request_type else None
            fields, part = self.flags(conn, req, row, item)
        stop = holds.classification(fields)
        if event.request_type and os.getenv("LLM_MODEL_SUPERVISOR") and os.getenv("OPENAI_API_KEY"):
            self._prepare_notice(fields)
        result = RoleResult(item)
        if fields.get("by_hand") == "fee" and not (
                event.request_type in CARE_REQUEST_TYPES and item.work_type != event.request_type):
            result = _fee_result(item, event.request_type, repeat=fields.get("repeat", False))
        elif not (stop and stop.skip_worker) and fields.get("intent") != "notice":
            # 인용 경계가 민감값 한가운데에 있어도 전체에서 가린 뒤에 자른다.
            masked = supervisor.safe_body(self.body)
            part = "\n".join(masked[a:b] for a, b in fields["consultation_spans"]) if fields.get("consultation_spans") else (
                masked[slice(*item.evidence_span)] if item.evidence_span else masked)
            if item.work_type == "consultation" and part != self.body:
                self.ports = replace(self.ports, schedule=owner_ports(consult_body=part).schedule)
            split = None
            if event.request_type not in (None, item.work_type):
                # 함께 적은 케어와 케어 글의 질문을 각각 접수한다. 원래 요청의 완료와 따로 남는다.
                with transaction() as conn:
                    split = commands.create_care_split(conn, event.org_id, dict(row, flags=fields))
                if split:
                    run_care_soon(split)
            if split and item.work_type not in CARE_REQUEST_TYPES:
                result = RoleResult(item, audit=dict(care_split_request_id=str(split)))
            elif split:
                label = "귀가" if item.work_type == "pickup" else "투약"
                result = RoleResult(item, cards=(CardDraft("needs_info", item.work_type, dict(
                    text=f"함께 적힌 {label} 부탁을 오늘 케어에 따로 올렸어요.",
                    reason=f"{label}은 오늘 케어에서 확인해 주세요.", evidence_ids=[str(event.source_id)])),))
            elif fields.get("by_hand") == "fee":
                result = _fee_result(item, event.request_type, repeat=fields.get("repeat", False))
            elif reason := BY_HAND.get(fields.get("by_hand")):
                result = _to_teacher(item, event.request_type, reason)
            else:
                result, = run_worker(self.ports, event, [(item, part, fields)],
                                     dict(self.inputs, claims={item: self.root}), None)
            if "care_spans" in fields and result.needs_info and not split:
                facts = " ".join(part[a:b] for a, b in fields["care_spans"])
                label = "귀가 인계자와 시각" if item.work_type == "pickup" else "투약명과 용량"
                payload = dict(text=f"{label} 확인 필요 {facts}".strip(), reason=f"{label} 확인이 필요해요.", evidence_ids=[str(event.source_id)])
                result = replace(result, cards=(CardDraft("needs_info", item.work_type, payload),), needs_info=())
            result, = self.ports.final_check(event, (result,))
            result = flow_audit.checked(result, self.ports.final_check)
        result = replace(stopped(result, stop), risk_reason=supervisor.card_risk_reason(fields))
        if fields.get("repeat") and fields.get("by_hand") != "fee":
            result = replace(result, reports=(*result.reports, Report("반복 민원")))
        _save(self.ports, event, self.root, result, self.inputs)
        self.review_pending(self.root)

    def review_pending(self, claim):
        """내부안만 남은 접수를 검토 대기로 바꾼다. 항목은 동시에 끝나므로 접수 종류의 항목이 닫힌 뒤에만 바꾼다.

        먼저 바꾸면 카드 없는 알림이 나간 뒤 답장 카드 알림이 또 나간다. 접수 잠금 아래에서 마지막에 끝난 항목이 바꾼다.
        """
        event = self.event
        if event.source_kind != "request":
            return
        with transaction() as conn:
            req, _ = _request(conn, event, lock=True)
            if not req or req["status"] != "classified" and not (event.request_type == "consultation"
                    and req["status"] in ("escalated", "needs_info") and req.get("risk_level") in (None, "normal")):
                return
            waiting, internal = conn.execute(text("""
                SELECT bool_or(d.work_type=:type AND d.status='open'),bool_or(d.work_type<>:type AND r.id IS NOT NULL)
                FROM agent_dispatch d LEFT JOIN agent_reviews r
                  ON (r.org_id,r.dispatch_id)=(d.org_id,d.id) AND r.kind<>'director_report'
                WHERE d.org_id=:org AND d.incident_id=:rid AND d.input_version=:version AND d.seq IS NOT NULL
            """), dict(org=event.org_id, rid=event.incident_id, version=event.input_version, type=event.request_type)).one()
            status = "awaiting_review" if internal else None
            if event.request_type == "consultation" and not waiting:
                status = conn.scalar(text("""SELECT CASE
                    WHEN bool_or(c.kind='consult_slots' AND c.status IN ('pending','in_review','on_hold')
                      AND EXISTS (SELECT FROM consultation_slots s WHERE s.card_id=c.id AND s.status='proposed')) THEN 'needs_info'
                    WHEN bool_or(r.kind<>'director_report') THEN 'awaiting_review'
                    WHEN bool_or(r.kind='director_report') THEN 'escalated' END
                    FROM agent_dispatch d JOIN agent_reviews r ON (r.org_id,r.dispatch_id)=(d.org_id,d.id)
                    LEFT JOIN cards c ON (c.org_id,c.id)=(r.org_id,r.card_id)
                    WHERE d.org_id=:org AND d.incident_id=:rid AND r.status IN ('pending','in_review','unassigned','on_hold')
                      AND (c.id IS NULL OR c.status IN ('pending','in_review','unassigned','on_hold'))
                """), dict(org=event.org_id, rid=event.incident_id))
            if status and not waiting and status != req["status"]:
                set_status(conn, req, status, action="checked", dispatch_id=str(claim.dispatch_id))

    def flags(self, conn, req, row, item):
        part = self.body[slice(*item.evidence_span)] if item.evidence_span else self.body
        if not req:
            return {}, part
        flags = conn.scalar(text("""
            SELECT detail->'flags' FROM events WHERE request_id=:rid AND action='assigned'
            AND detail->>'dispatch_id'=:key AND detail ? 'flags'
        """), dict(rid=req["id"], key=str(row["id"])))
        saved = flags or {k: req[k] for k in ("risk_level", "risk_category", "urgency", "intent") if req[k]}
        fields = supervisor.validate_proposal(item.work_type, part, {})
        fields.update(saved)
        fields["risk_reason"] = supervisor.card_risk_reason(saved) if flags else supervisor.card_risk_reason(fields)
        if reason := self.inputs.get("risk_reasons", {}).get(item.seq):
            fields["risk_reason"] = reason
        if flags and item.work_type == "inquiry":
            fields.setdefault("child_info", "other")
        if fields.get("by_hand") == "urgent":
            # 위험은 글 전체를 맡은 첫 항목이 보고한다. 함께 적은 요청은 다시 올리지 않고 담임에게 남긴다.
            fields.update(urgency="normal", risk_level="normal")
        elif req["urgency"] == "urgent":
            fields["urgency"] = "urgent"
        return fields, part

    def inherited(self, pieces):
        """이어 받은 질문의 분류만 남긴다. 새 글은 AI가 보지 못해 분류한 기록이 없는 글로 둔다."""
        return {i: fields for i, (_, (_, end), fields) in enumerate(pieces, 1) if end <= getattr(self.body, "latest_start", 0)}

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
                        self.plan = self.inherited(pieces)
                        self.plan.update({
                            i: item_fields
                            for i, (_, _, item_fields) in enumerate(pieces, 1)
                            if item_fields.get("by_hand") == "fee" or item_fields.get("fee_report")
                        })
                    else:
                        items = () if event.request_type else (WorkItem(1, event.source_kind),)
                    for key in self.register(conn, org, self.root, items):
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
                fields = {}
                finish, shared = store.complete, None
                if req or not event.request_type:
                    fields, _ = self.flags(conn, req, row, item)
                    stop = holds.classification(fields)
                    if req and _booked(conn, req, item, key):
                        result = _after_booking(stopped(result, stop))
                    elif fields.get("by_hand") == "fee":
                        result = _fee_result(item, req["type"], repeat=fields.get("repeat", False))
                        result = stopped(result, stop)
                    elif (stop and stop.skip_worker) or fields.get("intent") == "notice":
                        result = stopped(result, stop)
                    else:
                        # 다시 보내도 끝내지 못한 상담과 따로 부탁한 둘째 상담은 담임이 이어받는다. 위험이 애매하면 원장이 먼저 본다.
                        if req and (item.work_type in ("inquiry", "complaint")
                                    or item.work_type == "consultation" and not stop and (reason == "card_missing"
                                         or req["type"] == "consultation" and store.is_ask(conn, org, key))):
                            result = _to_teacher(item, req["type"], HANDOFF_FACTS[reason])
                        else:
                            result = RoleResult(item, reports=(Report(HANDOFF_FACTS[reason]),))
                        if reason in ("ai_failed", "ai_timeout"):
                            finish = store.fail
                    record(conn, req or {"org_id": org, "id": None}, "checked", handoff_reason=reason, dispatch_id=str(key))
                owners = replace(self.ports, transaction=lambda: nullcontext(conn), store=_Ports(store, complete=finish))
                # 3분 초과는 늦게 온 답을 그 카드에 채우므로 항목마다 카드를 따로 둔다.
                if reason == "card_missing" and result.cards and (shared := _failed_card(conn, org, key)):
                    owners = replace(owners, cards=_Ports(cards, save_card=lambda *_: shared))
                result = replace(result, risk_reason=supervisor.card_risk_reason(fields))
                _save(owners, event, claim, result, {})
                if reason == "ai_timeout":
                    self.remember_late(conn, claim, item)
                if req and not shared:
                    _advance(conn, req, claim, result)
            self.review_pending(claim)
            if reason == "card_missing":
                self.notify_review_only()

    def notify_review_only(self):
        """공개 카드 없이 검토함에만 남은 끊긴 문의·민원·상담을 담임에게 한 번 알린다.

        함께 끊긴 접수 종류의 항목이 있으면 그 카드 알림 하나로 충분하다. 접수 종류의 항목이 닫힌 뒤, 이번 넘기기에서 나간 알림이 없을 때만 보낸다.
        """
        from app.modules.notifications.notifications import enqueue

        event = self.event
        if event.source_kind != "request":
            return
        with transaction() as conn:
            req, _ = _request(conn, event, lock=True)
            if not req:
                return
            for review in conn.execute(text("""
                WITH cut AS (
                    SELECT d.id,d.work_type,max(e.created_at) AS at FROM agent_dispatch d JOIN events e
                      ON (e.org_id,e.request_id,e.detail->>'dispatch_id')=(d.org_id,d.incident_id,d.id::text)
                    WHERE d.org_id=:org AND d.incident_id=:rid AND d.input_version=:version AND d.seq IS NOT NULL
                      AND e.detail->>'handoff_reason'='card_missing' GROUP BY d.id,d.work_type)
                SELECT r.id,cut.work_type,coalesce(r.assignee_id,(SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active
                                                    ORDER BY id LIMIT 1)) AS recipient,
                       greatest((SELECT min(at) FROM cut),cut.at-interval '5 minutes') AS since
                FROM cut JOIN agent_reviews r ON (r.org_id,r.dispatch_id)=(:org,cut.id)
                WHERE cut.work_type=ANY(:kinds) AND r.kind IN ('needs_info','reply_draft') AND r.card_id IS NULL
                  AND r.status IN ('pending','unassigned') AND NOT EXISTS (
                    SELECT FROM agent_dispatch m WHERE m.org_id=:org AND m.incident_id=:rid AND m.input_version=:version
                      AND m.work_type=:type AND m.seq IS NOT NULL AND m.status='open')
                ORDER BY r.id
            """), dict(org=event.org_id, rid=event.incident_id, version=event.input_version, type=event.request_type,
                      kinds=list(REVIEW_NAMES))).all():
                if review.recipient and not conn.scalar(text("""
                    SELECT EXISTS (SELECT FROM notifications WHERE org_id=:org AND request_id=:rid
                      AND recipient_id=:recipient AND created_at>=:since)
                """), dict(org=event.org_id, rid=req["id"], recipient=review.recipient, since=review.since)):
                    enqueue(conn, dict(card_id=None, created_at=datetime.now(KST)), req, review.recipient, "new_card",
                            f"{REVIEW_NAMES[review.work_type]} 검토함에서 확인해 주세요.", dedupe_key=f"handoff_review:{review.id}:{review.recipient}")


def _manual(item, problem):
    check = dict(passed=False, issues=[dict(field="출처", problem=problem)], attempt=0)
    return RoleResult(item, (CardDraft("reply_draft", "manual", {"check_result": check}),))


def _to_teacher(item, request_type, reason):
    """AI 초안 없이 담임이 직접 처리할 항목이다."""
    if item.work_type in ("inquiry", "complaint"):
        return _manual(item, reason)
    if item.work_type == request_type:
        # 상담 접수의 공개 카드는 보호자에게 갈 글이라 문안을 비워 둔다.
        draft, = _manual(replace(item, work_type="inquiry"), reason).cards
        return RoleResult(item, (replace(draft, kind="needs_info"),))
    return RoleResult(item, needs_info=(reason,))


def _fee_result(item, request_type, *, repeat=False):
    if item.work_type == request_type and request_type in ("inquiry", "complaint"):
        reason = FEE_REPLY_REASON + (" 최근 30일에 같은 주제 민원이 세 번 이상 들어왔어요." if repeat else "")
        return RoleResult(item, cards=(CardDraft("reply_draft", "manual", {"text": "", "reason": reason}),))
    return RoleResult(item, reports=(Report(FEE_REPORT_REASON),))


def _failed_to_teacher(result, request_type):
    """도구나 모델 장애로 끝난 회신·상담은 3분 초과와 같이 담임에게 넘긴다. 투약·귀가는 접수 화면에 이미 있다."""
    rest = tuple(h for h in result.holds if h.code != HoldCode.TOOL_FAILURE)
    if (result.item.work_type not in supervisor.RISK_TYPES or result.cards or result.needs_info
            or len(rest) == len(result.holds)):
        return result
    from app.modules.requests.runner import HANDOFF_FACTS

    empty = _to_teacher(result.item, request_type, HANDOFF_FACTS["ai_failed"])
    # 장애 보류를 남기면 담임이 카드에서 답을 보낼 수 없다.
    return replace(result, cards=empty.cards, needs_info=empty.needs_info, holds=rest)


def _booked(conn, req, item, key):
    """이미 잡은 상담에 이어 쓴 글의 상담 항목인지. 따로 부탁한 둘째 상담은 검토로 남으니 뺀다."""
    return (req["type"], req["status"]) == (item.work_type, "sent_or_booked") and item.work_type == "consultation" and not store.is_ask(
        conn, req["org_id"], key)


def _after_booking(result):
    """잡은 시간은 두고 담임이 읽고 답하게 한다. 새 시간을 찾으면 확정한 상담이라 저장하지 못한다."""
    card = _to_teacher(result.item, "consultation", "상담 시간을 정한 뒤 보호자가 이어 쓴 글이에요.")
    return replace(card, reports=result.reports, risk_reason=result.risk_reason)


def _failed_card(conn, org, key):
    """한 글의 문의 여럿이 함께 실패하거나 끊기면 먼저 만든 빈 답장 카드와 알림을 같이 쓴다."""
    return conn.scalar(text("""
        SELECT r.card_id FROM agent_dispatch d JOIN agent_dispatch s
          ON (s.org_id,s.incident_id,s.input_version,s.work_type)=(d.org_id,d.incident_id,d.input_version,d.work_type)
        JOIN agent_reviews r ON (r.org_id,r.dispatch_id)=(s.org_id,s.id)
        WHERE d.org_id=:org AND d.id=:key AND s.id<>d.id AND s.status<>'open' AND r.card_id IS NOT NULL
          AND (r.kind,r.purpose,r.status)=('reply_draft','manual','pending') LIMIT 1
    """), dict(org=org, key=key))


def run_care_soon(request_id):
    """나눠 만든 요청을 바로 실행한다. 실패해도 주기 점검이 다시 집는다."""
    from app.core import jobs

    try:
        if jobs.settings.run_in == "worker":
            jobs.publish("request", request_id)
        else:
            from threading import Thread
            from app.modules.requests.runner import run_request
            Thread(target=run_request, args=(request_id,), daemon=True).start()
    except Exception as error:
        log.warning("나눈 케어 요청 실행 생략 error_type=%s", type(error).__name__)


def _item(row):
    span = (row["evidence_start"], row["evidence_end"]) if row["evidence_start"] is not None else None
    return WorkItem(row["seq"], row["work_type"], span)


_RECHECK_SOURCES = ("photo", "daily_note")


def _recheck(conn, row, asked=None):
    """asked는 이 배정의 준비물을 밖에서 AI에게 물은 (읽은 자료, 판단)이다. 없으면 자료를 들고 나가 묻고 다시 들어온다."""
    from app.core import scope
    from app.modules.daily_notes import review, runner, supplies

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
        actor_id, recheck_id = conn.execute(text("""
            SELECT e.actor_id,e.id FROM events e JOIN agent_reviews r ON e.detail->>'review_id'=r.id::text
            WHERE e.org_id=:org AND r.org_id=:org AND r.dispatch_id=:key AND e.action='checked'
              AND e.actor_type='user' AND e.detail->>'review_action'='recheck' ORDER BY e.id DESC LIMIT 1
        """), dict(org=org, key=key)).first() or (None, None)
        try:
            actor = commands._user(conn, org, actor_id, "teacher", "director")
            target = build_scope(conn, org, actor, classroom_id=row["classroom_id"], child_id=row["child_id"])
        except (ApiError, PermissionError):
            report = Report("사진 재점검 요청자의 권한을 확인할 수 없어요.")
            store.complete(conn, org, claim, RoleResult(item, reports=(report,)))
            # 같은 사유라도 다른 재점검 요청이면 이전 보고에 대한 원장 확인을 이어받지 않는다.
            payload = {"summary": report.reason, "evidence_ids": [recheck_id] if recheck_id is not None else []}
            cards.save_review(conn, org, key, CardDraft("director_report", "human", payload))
            return
        event = Incident(org, row["incident_id"], "photo", UUID(row["source_id"]), row["input_version"],
                         None, target, row["trace_id"])
        owners = replace(owner_ports(), transaction=lambda: nullcontext(conn))
        # 한 아이의 검토에 여러 사진을 선택했다면 대표 사진 외의 근거도 현재 권한으로 다시 읽는다.
        ids = next((r["payload"].get("evidence_ids") for r in cards.reviews(conn, org, key)
                    if r["kind"] == "needs_info" and r["purpose"] == "photo"), None)
        if ids and ids != [row["source_id"]]:
            owners.photos.photo_results(conn, org, target, tuple(map(UUID, ids)))
        result = owners.photos.review_photos(conn, org, event, item)
        _save(owners, event, claim, result, {})
        return

    # 반 전체의 현재 근거만 재검사한다. 초안 재생성과 보류 해제는 기존 교사 결정을 따른다.
    if review.batch(conn, UUID(row["source_id"]))["status"] == "done":
        return store.complete(conn, org, claim, RoleResult(item))
    teacher = commands._user(conn, org, row["teacher_id"], "teacher")
    batch = scope.note_input_in_scope(teacher, UUID(row["source_id"]), connection=conn)
    if (batch["author_id"], batch["classroom_id"]) != (teacher.id, row["classroom_id"]):
        raise PermissionError("마감 대상이 달라요")
    target = build_scope(conn, org, teacher, classroom_id=row["classroom_id"])
    payload = runner._payload(conn, dict(batch, target=target))
    result = stopped(RoleResult(item), holds.empty_close(*runner.close_inputs(payload)))
    if not result.holds and payload["supplies"].strip():
        material = supplies.material(conn, target, batch["note_date"], payload["supplies"])
        if material and not asked:
            raise supplies.Undecided(material, payload)
        if material and (hold := supplies.settle(asked[1], asked[0], material)["hold"]):
            result = RoleResult(item, holds=(hold,))
    store.complete(conn, org, claim, result)


def _lock_attempt(conn, row):
    # 접수 잠금 뒤 같은 시도를 잠가야 store.claim까지 새 재점검이 끼어들지 않는다.
    return conn.scalar(text("""
        SELECT 1 FROM agent_dispatch WHERE org_id=:org_id AND id=:id AND attempt=:attempt
          AND status='open' AND lease_until IS NULL FOR UPDATE SKIP LOCKED
    """), row)


def _first_requeue_attempt(conn, row):
    # 번호 없는 큐 ID는 첫 재전달에만 쓴다. 순회 이력이 없는 직접 실행이면 None이다.
    return conn.scalar(text("""
        SELECT coalesce(detail->>'attempt','0')::integer FROM events
        WHERE org_id=:org AND action='agent_requeued' AND detail->>'dispatch_id'=:key
        ORDER BY id LIMIT 1
    """), dict(org=row["org_id"], key=str(row["id"])))


def _record_recheck_failure(dispatch_id, expected_attempt, error):
    key, _, number = str(dispatch_id).partition(":")
    if number:
        if expected_attempt is not None and int(number) != expected_attempt:
            return False
        expected_attempt = int(number)
    with transaction() as conn:
        row = conn.execute(text("""
            SELECT * FROM agent_dispatch WHERE id=:id AND status='open' AND lease_until IS NULL
              AND source_kind IN ('photo','daily_note') AND seq IS NOT NULL FOR UPDATE SKIP LOCKED
        """), {"id": key}).mappings().one_or_none()
        if not row or (expected_attempt is not None and row["attempt"] != expected_attempt):
            return False
        count = conn.scalar(text("""
            SELECT count(*) FROM events WHERE org_id=:org AND action='checked'
              AND detail->>'dispatch_id'=:key AND detail->>'recheck_failed'='true'
              AND id>coalesce((SELECT max(id) FROM events WHERE org_id=:org AND action='checked'
                AND detail->>'dispatch_id'=:key AND detail->>'retry_reset'='true'),0)
        """), {"org": row["org_id"], "key": key}) + 1
        record(conn, {"org_id": row["org_id"], "id": None}, "checked", dispatch_id=key,
               recheck_failed=True, error_type=type(error).__name__, retry_count=count-1)
        if count <= AUTO_RETRY_LIMIT:
            return False
        return _finish_recheck_handoff(conn, row)


def _finish_recheck_handoff(conn, row):
    claim = store.claim(conn, row["org_id"], row["id"], datetime.now(KST) + INTERVAL)
    if claim is None:
        return False
    summary = ("사진" if row["source_kind"] == "photo" else "알림장 마감") + " 재점검이 여러 번 실패했어요. 직접 확인해 주세요."
    store.complete(conn, row["org_id"], claim, RoleResult(_item(row), reports=(Report(summary),)))
    reset_id = conn.scalar(text("""
        SELECT max(id) FROM events WHERE org_id=:org AND action='checked'
          AND detail->>'dispatch_id'=:key AND detail->>'retry_reset'='true'
    """), {"org": row["org_id"], "key": str(row["id"])})
    cards.save_review(conn, row["org_id"], row["id"], CardDraft("director_report", "human",
                      {"summary": summary, "evidence_ids": [reset_id] if reset_id else []}))
    return True


def _expired_recheck_limit(conn, row):
    return conn.scalar(text("""
        SELECT coalesce((detail->>'retry_exhausted')::boolean,false) FROM events
        WHERE org_id=:org AND action='checked' AND detail->>'dispatch_id'=:key
          AND detail->>'retry_expired'='true'
          AND id>coalesce((SELECT max(id) FROM events WHERE org_id=:org AND action='checked'
            AND detail->>'dispatch_id'=:key AND detail->>'retry_reset'='true'),0)
        ORDER BY id DESC LIMIT 1
    """), {"org": row["org_id"], "key": str(row["id"])}) or False


def run_dispatch(dispatch_id, *, handoff=False, expected_attempt=None, inputs=None):
    from app.core.config import settings
    from app.modules.daily_notes import supplies

    options = dict(handoff=handoff, expected_attempt=expected_attempt, inputs=inputs)
    try:
        try:
            return _run_dispatch_once(dispatch_id, **options)
        except supplies.Undecided as need:
            decided = supplies.decide(need.material, need.payload, live=settings.daily_note_writer == "graph")
            return _run_dispatch_once(dispatch_id, **options, asked=(need.material, decided))
    except Exception as error:
        if _record_recheck_failure(dispatch_id, expected_attempt, error):
            return
        raise


def _run_dispatch_once(dispatch_id, *, handoff=False, expected_attempt=None, inputs=None, asked=None):
    from app.modules.requests import runner

    if expected_attempt is None and isinstance(dispatch_id, str) and ":" in dispatch_id:
        dispatch_id, number = dispatch_id.split(":", 1)
        expected_attempt = int(number)
    with transaction() as conn:
        row = conn.execute(text("SELECT * FROM agent_dispatch WHERE id=:id AND status='open'"),
                           dict(id=dispatch_id)).mappings().one_or_none()
        if not row or row["lease_until"]:
            return
        if expected_attempt is None and row["attempt"] > 1:
            expected_attempt = _first_requeue_attempt(conn, row)
        if expected_attempt is not None and row["attempt"] != expected_attempt:
            return
        if row["source_kind"] in _RECHECK_SOURCES and row["seq"] is not None and row["attempt"] > 1:
            if _lock_attempt(conn, row):
                if handoff and _expired_recheck_limit(conn, row):
                    return _finish_recheck_handoff(conn, row)
                return _recheck(conn, row, asked)
            return
        if row["source_kind"] not in SOURCES:
            return
        correction = row["source_kind"] == "event_check" and row["work_type"] == "correction"
        if row["source_kind"] == "event_check" and not correction:
            return  # 이관 전 옛 물음은 읽기 전용으로 남긴다.
        if row["source_kind"] in DOCUMENT_JOBS or correction:
            # 맞춰 보기는 이 자료의 일정을 다 읽은 뒤에 한다. 읽기가 끝나면 바로 이어서 부른다.
            if row["source_kind"] == "doc_compare" and conn.scalar(text(f"SELECT {READING}"), dict(org=row["org_id"], doc=row["source_id"])):
                return
            if not _lock_attempt(conn, row):
                return
            claim = store.claim(conn, row["org_id"], row["id"], datetime.now(KST) + INTERVAL)
        else:
            event = _incident(conn, row)
            org, inputs, body = event.org_id, dict(inputs or {}), ""
            if event.request_type:
                req, body = _request(conn, event, lock=True)
            if not _lock_attempt(conn, row):
                return
            claim = store.claim(conn, org, row["id"], datetime.now(KST) + INTERVAL)
            if not claim:
                return
            if event.request_type and not req:
                if row["seq"] is None:
                    store.register_items(conn, org, claim, ())
                else:
                    _pass_over(conn, event, claim, _item(row))
                return
    if correction:
        from app.modules.documents import correction_jobs
        if claim:
            correction_jobs.run(row, claim, handoff=handoff)
        return
    if row["source_kind"] in DOCUMENT_JOBS:
        from app.modules.documents import compare_jobs, event_jobs, menu_jobs
        if claim:
            dict(menu_read=menu_jobs, event_read=event_jobs, doc_compare=compare_jobs)[row["source_kind"]].run(
                row, claim, handoff=handoff)
        return
    token = active_trace_id.set(event.trace_id)
    run = None
    try:
        run = _Run(event, claim, body, inputs)
        if handoff:
            return run.handoff("card_missing")
        name = TRACE_NAMES.get(event.source_kind)
        future = runner.start(feature(name)(run.execute) if name else run.execute, row)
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
        if run:
            run.finished.set_result(None)
        active_trace_id.reset(token)


def run_source(kind, source_id):
    source_id = UUID(str(source_id))
    with transaction() as conn:
        if store.started_design(conn, kind, source_id) == "legacy":
            return False
        keys = conn.execute(text("""
            SELECT id,attempt FROM agent_dispatch WHERE source_kind=:kind AND source_id=:id
              AND status='open' AND lease_until IS NULL ORDER BY input_version,seq
        """), dict(kind=kind, id=str(source_id))).all()
    for key, attempt in keys:
        run_dispatch(key, expected_attempt=attempt)
    return True


def _retry_report(row):
    with transaction() as conn:
        item = store.get_dispatch(conn, row.org_id, row.dispatch_id)
        if item["source_kind"] != "request":
            return
        req, _ = _request(conn, _incident(conn, item), lock=True)
        if req:
            draft = CardDraft("director_report", "human", row.payload)
            review_id = cards.save_review(conn, row.org_id, row.dispatch_id, draft)
            # 교사가 나중에 올린 보고는 원래 배정 결과를 바꾸지 않는다. 자동 보고의 알림만 복구한다.
            reviews = cards.reviews(conn, row.org_id, row.dispatch_id)
            if _automatic_report(item, reviews):
                report = next(r for r in reviews if r["id"] == review_id)
                _notify_followup(conn, req, row.dispatch_id, [report], retry=True)


def _retry_followup(row):
    from app.modules.notifications.notifications import enqueue_missing_followup

    with transaction() as conn:
        item = store.get_dispatch(conn, row.org_id, row.dispatch_id)
        req, _ = _request(conn, _incident(conn, item), lock=True)
        if not req or req["type"] in CARE_REQUEST_TYPES or req["status"] not in ("awaiting_review", "needs_info"):
            return
        event = _followup_event(conn, req, item, retry=True)
        if not event:
            return
        # 순회 목록을 읽은 뒤 원장이 먼저 재배정했다면 지금 담당자에게만 연결한다.
        card = cards.get_card(conn, row.org_id, row.card_id)
        if card["request_id"] != req["id"] or card["status"] not in ("unassigned", "pending"):
            return
        enqueue_missing_followup(conn, event, req, card)


def sweep(now, mode):
    """각 배정의 재전달 시각을 같은 잠금 아래 남긴다. 전송 실패도 다음 회차에 인계한다."""
    from app.core.jobs import isolated_step, publish
    from app.modules.notifications.notifications import missing_followups

    pending = []
    with transaction() as conn:
        reports = conn.execute(text("""
            SELECT r.org_id,r.dispatch_id,r.payload FROM agent_reviews r
            WHERE kind='director_report' AND purpose='human' AND status='unassigned' AND card_id IS NULL
              AND EXISTS (SELECT FROM users WHERE org_id=r.org_id AND role='director' AND is_active)
            ORDER BY r.incident_id,r.dispatch_id
        """)).all()
        followups = missing_followups(conn)
    for row in reports:
        isolated_step("director_report", lambda: _retry_report(row))
    for row in followups:
        isolated_step("parent_message", lambda: _retry_followup(row))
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
              AND NOT (source_kind='event_check' AND work_type IS DISTINCT FROM 'correction')
              AND lease_until IS NULL AND (created_at<=:before OR source_kind<>'request' OR attempt>1)
              AND NOT (source_kind='doc_compare' AND EXISTS (
                  SELECT FROM agent_dispatch r WHERE r.org_id=agent_dispatch.org_id AND r.source_kind='event_read'
                    AND r.source_id=agent_dispatch.source_id AND r.status='open'))
            ORDER BY id FOR UPDATE SKIP LOCKED
        """), args).mappings():
            key, org = row["id"], row["org_id"]
            last, requeued_before = conn.execute(text("""
                SELECT max((detail->>'requeued_at')::timestamptz)
                           FILTER (WHERE coalesce(detail->>'attempt','0')=:attempt), count(*) > 0
                FROM events
                WHERE org_id=:org AND action='agent_requeued' AND detail->>'dispatch_id'=:key
            """), dict(org=org, key=str(key), attempt=str(row["attempt"]))).one()
            if last and last > args["before"]:
                continue
            if not last:
                rid = row["source_id"] if row["source_kind"] == "request" else None
                record(conn, {"org_id": org, "id": rid}, "agent_requeued", dispatch_id=str(key),
                       trace_id=row["trace_id"], attempt=row["attempt"], requeued_at=now.isoformat())
            retry_exhausted = conn.scalar(text("""
                SELECT coalesce((detail->>'retry_exhausted')::boolean,false) FROM events
                WHERE org_id=:org AND action='checked' AND detail->>'dispatch_id'=:key
                  AND detail->>'retry_expired'='true'
                  AND id>coalesce((SELECT max(id) FROM events WHERE org_id=:org AND action='checked'
                      AND detail->>'dispatch_id'=:key AND detail->>'retry_reset'='true'),0)
                ORDER BY id DESC LIMIT 1
            """), dict(org=org, key=str(key))) or False
            pending.append((key, row["attempt"], bool(last), requeued_before, retry_exhausted))
    for key, attempt, exhausted, requeued_before, retry_exhausted in pending:
        if mode == "worker" and not exhausted and not retry_exhausted:
            # 같은 배정의 다음 재전달부터는 이전 큐 작업과 구별되는 ID를 쓴다.
            publish("agent_dispatch", f"{key}:{attempt}" if requeued_before else key)
        else:
            isolated_step("agent_dispatch", lambda: run_dispatch(
                key, handoff=exhausted or retry_exhausted, expected_attempt=attempt))
    return len(pending)
