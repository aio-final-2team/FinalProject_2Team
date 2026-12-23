"""답변 담당. 감독이 조회한 자료와 접수 판을 확인하고 사람이 검토할 초안만 반환한다."""

from app.modules.memories.records import draft_run, dialogue_input, observed_model
from app.modules.memories.prompt_policy import dialogue as compact_dialogue
import logging
from datetime import date

from sqlalchemy import text

from agents.compare.holds import answer_gap
from agents.graphs import answer as writing
from agents.graphs.gather import pick_candidates
from agents.graphs.search_audit import selected
from agents.graphs.role_tools import stopped
from agents.llm import ModelError, OpenAIModel
from app.core import users
from app.core.db import transaction
from app.core.memory_context import dialogue_window
from app.core.request_rules import RECLASSIFY_TYPES
from app.modules.cards import commands as cards
from app.modules.daily_notes import ports as notes
from app.modules.documents import answer, ports, private_reply, tools
from app.modules.documents.ports import calendar, documents, forecast, law_article, save_public_source
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Incident, RoleResult, WorkItem
from app.modules.orchestration.scope import build_scope
from app.modules.requests import ports as requests, redraft, supervisor
from app.modules.requests import audit

log = logging.getLogger(__name__)

__all__ = ["calendar", "documents", "forecast", "law_article", "save_public_source", "draft_answer"]


class SkippedReply(RoleResult):
    """정상적으로 생략한 항목은 감독의 미완료 보고 대상에서 제외한다."""


class _Model(OpenAIModel):
    """전송 장애는 감독에게 넘긴다. 인용과 문안 검사에 따른 수정은 기존 규칙을 쓴다."""

    def __init__(self, role):
        super().__init__(role, retry_delays=())

    def json(self, system, user):
        try:
            return super().json(system, user)
        except ModelError as error:
            from openai import APIConnectionError, APITimeoutError
            if error.format:
                raise
            cause = error.__cause__
            if isinstance(cause, (TimeoutError, APITimeoutError)):
                raise TimeoutError from error
            if isinstance(cause, (ConnectionError, APIConnectionError)):
                raise ConnectionError from error
            raise RuntimeError("답변 모델 오류") from error


def legacy_answer(req, forecast=None):
    """기존 legacy 검색·인용·재작성은 그대로 실행하고 모델 의존성만 요청별로 가린다."""
    from inspect import unwrap
    from types import FunctionType, SimpleNamespace
    from agents.llm import feature

    def bind(func, **dependencies):
        local = FunctionType(func.__code__, func.__globals__ | dependencies, func.__name__,
                             func.__defaults__, func.__closure__)
        local.__kwdefaults__ = func.__kwdefaults__
        return local

    names = supervisor.request_names(req)
    who = answer.request_who(req)
    def factory(role):
        return supervisor.RequestModel(writing.OpenAIModel(role), names, protected=answer.protected_names(who))
    # 비교판 tools._bind와 같은 명시적 의존성 주입이다. 공유 모듈의 전역은 바꾸지 않는다.
    draft = feature("문의 답변 초안")(bind(unwrap(writing.draft_answer), OpenAIModel=factory))
    # 기록 래퍼 바깥을 복제하면 실제 함수의 검색 모델은 바뀌지 않는다. 본체에 주입한 뒤 같은 기록을 감싼다.
    # writer·checker가 빠져 본체가 writing.OpenAIModel로 넘어가도 같은 이름 가림 모델을 쓴다.
    scoped = draft_run("reply", "request")(bind(unwrap(answer.answer_for_request), writing=SimpleNamespace(
        draft_answer=draft, gather_on=writing.gather_on, fallback=writing.fallback, OpenAIModel=factory)))
    return scoped(req, writer=factory("DOCUMENT"), checker=factory("CHECKER"), forecast=forecast)


def current_input(conn, req, version):
    rows = requests.messages(conn, req["org_id"], req["id"])
    latest = requests.latest_parent_version(rows)
    return latest is not None and latest == version


def request_input(conn, incident):
    """20의 감독 호출과 답변 담당이 같은 메시지 판·대화 범위를 사용한다."""
    org, rid, scope = incident.org_id, incident.source_id, incident.scope
    if (incident.source_kind != "request" or incident.incident_id != rid or scope.actor_id != scope.guardian_id
            or store.started_design(conn, "request", rid) != "a"):
        raise PermissionError("A 보호자 요청이 필요해요")
    req = requests.get_request(conn, org, rid)
    if (req["type"], req["requester_id"], req["child_id"], req["classroom_id"]) != (
            incident.request_type, scope.guardian_id, scope.child_id, scope.classroom_id):
        raise PermissionError("접수와 배정 범위가 달라요")
    parent = users.get_user(scope.actor_id, conn)
    teacher = users.get_user(scope.teacher_id, conn) if scope.teacher_id else None
    if not parent or parent.role != "parent" or (scope.teacher_id and not teacher):
        raise PermissionError("보호자와 담임을 확인해 주세요")
    build_scope(conn, org, parent, classroom_id=scope.classroom_id, child_id=scope.child_id,
                teacher=teacher, request_id=rid)
    body, rows = redraft.conversation(conn, req, input_version=incident.input_version)
    if len(rows) > 1:
        req["previous_text"] = next((r["body"] for r in reversed(rows)
                                     if r["sender_role"] in ("teacher", "director")), "")
    return dict(req, body=body, created_at=rows[-1]["created_at"], teacher_id=scope.teacher_id, _memory_dialogue=rows)


def _personal(conn, scope, sources, *, lock=False):
    """도구가 돌려준 개인 근거는 날짜와 참조 ID만 사용해 주인에게 다시 읽는다."""
    readers = {"daily_note": notes.daily_notes, "daily_record": notes.child_records, "care_request": notes.care}
    groups = {}
    for source in sources:
        kind = source.get("source")
        if kind in readers:
            key, day = writing.PERSONAL[kind]
            groups.setdefault((kind, date.fromisoformat(source[day])), set()).add(source[key])
    for (kind, day), ids in groups.items():
        key = writing.PERSONAL[kind][0]
        options = {"lock": True} if lock and kind == "daily_record" else {}
        for chunk in readers[kind](conn, scope.org_id, scope, day, **options):
            if chunk[key] in ids:
                yield chunk


def _unsearched(sources):
    """비어 있던 조회와 예보·법령은 원 자료를 찾아본 것이 아니다. 그것뿐이면 자료 찾기를 건너뛰지 않는다."""
    return all("tool" in s or s.get("doc_type") in ("law", "public_data") for s in sources)


def _candidates(conn, scope, req, sources, care_days=()):
    """투약·귀가 조회는 코드가 쓴 상태 줄로 바꿔 담는다. 이 줄은 작성 AI에게 가지 않는다."""
    chunks = _searched(conn, scope, req, sources)
    if req["type"] != "inquiry" or not scope.child_id:
        return chunks
    return [*private_reply.care_chunks(conn, scope, sources, care_days), *writing.without_care(chunks)]


def _searched(conn, scope, req, sources):
    job, org = req["type"], scope.org_id
    allowed, groups = tools.allowed_doc_types(job), []
    if _unsearched(sources):
        query = req["body"].strip()[-tools.MAX_QUERY:]
        groups = [documents(conn, org, scope, job, kind, query) for kind in allowed]
        if job == "inquiry" and not sources:
            days = answer.asked_days(req["body"], answer.asked_on(req))
            for day in days:
                if not 0 <= (scope.today - day).days <= tools.DAYS_BEFORE:
                    continue
                if writing.child_day_question(req["body"]):
                    groups.append(notes.daily_notes(conn, org, scope, day))
                if writing.child_about_question(req["body"]):
                    groups.append(notes.child_records(conn, org, scope, day))

    # 검색·달력 조각의 실제 종류와 본문은 등록된 자료에서만 가져온다.
    scores = {}
    public = ("law",) if job == "complaint" else ("law", "public_data")
    for source in sources:
        ref = source.get("chunk_id", source.get("id"))
        if source.get("doc_type") in public:
            ref = save_public_source(conn, org, source)
        if type(ref) is int:
            scores[ref] = source.get("score", 1.0)
    rows = ports._chunks(conn, org, scope, (*allowed, *public), ids=list(scores)) if scores else []
    chunks = [dict(row, score=scores[row["chunk_id"]]) for row in rows]
    if job == "inquiry":
        chunks.extend(_personal(conn, scope, sources))
    result = pick_candidates([chunks, *groups])
    return selected(conn, req, groups, result) if groups else result


def _verify(conn, scope, job, evidence):
    docs = [e for e in evidence if e.get("chunk_id") is not None]
    verified = ports.verified_evidence(conn, scope.org_id, scope, job, docs) if docs else []
    personal = [e for e in evidence if e.get("chunk_id") is None]
    if personal:
        if job != "inquiry":
            raise PermissionError("민원에는 개인 근거를 쓸 수 없어요")
        chunks = {writing._evidence_key(c): c for c in _personal(conn, scope, personal, lock=True)}
        citations, valid = writing._verified_evidence(personal, chunks, strict=True)
        if not valid:
            raise ValueError("개인 근거가 달라졌어요")
        verified.extend(citations)
    return verified


def _correction(incident, item, sources):
    """04의 schedule_read 결과에서 충돌한 일정표 날짜만 조건부로 인용한다."""
    if incident.request_type or incident.scope.guardian_id or incident.source_kind not in ("event_check", "daily_note"):
        raise PermissionError("교직원 행사 점검만 정정할 수 있어요")
    check = next((s for s in sources if "conflicts" in s and "facts" in s), None)
    if not check or not check["conflicts"]:
        return SkippedReply(item)
    conflicts = check["conflicts"]
    affected = {ref for c in conflicts for ref in c.get("ids", [])}
    affected.update(c["id"] for c in conflicts if "id" in c)
    facts = [r for r in check["facts"] if r.get("source") in ("notice", "schedule")]
    ids = list(dict.fromkeys(r["id"] for r in [*facts, *conflicts] if r.get("source") in ("notice", "schedule")))
    if not ids:
        return SkippedReply(item)
    schedule = [f for f in facts if f["source"] == "schedule" and f.get("date")]
    schedule = [f for f in schedule if f["id"] in affected] or schedule
    message = "행사 자료의 날짜와 요일이 맞지 않아 원장님 확인 후 정정해 안내드릴게요."
    if len({f["date"] for f in schedule}) == 1:
        day = schedule[0]
        message = f"원장님 확인 결과 일정표가 맞으면 행사 일정을 {day['date']}({day['weekday']})로 정정해 안내드릴게요."
    payload = dict(text=message, evidence_ids=ids)
    return RoleResult(item, cards=(CardDraft("reply_draft", "correction", payload),))


@draft_run("reply", "request")
def draft_answer(incident: Incident, item: WorkItem, sources: list[dict]) -> RoleResult:
    job, scope = item.work_type, incident.scope
    if job == "correction":
        return _correction(incident, item, sources)
    if job not in RECLASSIFY_TYPES or not (incident.request_type == job or
                                          (incident.request_type == "consultation" and job == "inquiry")):
        raise PermissionError("답변 배정이 아니에요")
    with transaction() as conn:
        req = request_input(conn, incident)
        if (not current_input(conn, req, incident.input_version) or req["intent"] == "notice"
                or "urgent" in (req["urgency"], req["risk_level"])):
            return SkippedReply(item)
        body = supervisor.safe_body(req["body"])
        if item.evidence_span:
            if item.evidence_span[1] > len(body):
                raise ValueError("질문 범위가 달라요")
            body = body[slice(*item.evidence_span)]
        body = dialogue_window(compact_dialogue(req, body))[1]
        dialogue_input(req, body)
        names = ports.other_child_names(conn, req)
        req.update(body=body, type=job)
        if (private := writing.child_info.get()) and scope.child_id:
            result = private_reply.reply(conn, scope, req, *private, sources)
            return _card(item, scope, req, result)
        masked = dict(req, body=supervisor.mask_request_names(body, names))
        # 담당이 원 자료나 아이 기록을 하나도 못 모았으면 legacy처럼 자료 찾는 AI가 검색어(날짜 포함)를 정한다. 모델은 트랜잭션 밖에서 부른다.
        gather_first = _unsearched(sources) and writing.gather_on()
        candidates = None if gather_first else _candidates(conn, scope, masked, sources)

    from agents.guardrails.sensitive import mask_nested

    who = answer.request_who(req)

    def model(role):
        return observed_model(supervisor.RequestModel(_Model(role), names, protected=answer.protected_names(who)),
                              role="checker" if role == "CHECKER" else "writer")

    if gather_first:
        from agents.graphs.gather import gather

        # 못 모으면(None·빈 목록) 아래에서 질문 원문 고정 검색으로 간다. 모은 조각은 등록 자료에서 다시 읽는다.
        # 담당이 이미 조회한 질문이면 아이 기록은 그 결과로 끝낸다. 다른 날 기록이나 돌봄 신청을 새로 열지 않는다.
        reader = dict(masked, child_id=None) if sources else masked
        with audit.incident_run(incident, "gather"):
            box = tools.RequestToolbox(reader)
            found = gather(masked["body"], box,
                           supervisor.RequestModel(OpenAIModel("GATHER"), names, protected=answer.protected_names(who)),
                           today=answer.asked_on(req), who=who, empty=writing.empty_reads.get() or ())
        with transaction() as conn:
            candidates = _candidates(conn, scope, masked, [*sources, *(found or ())], box.care_days)

    def more():
        """질문 글로 이 업무에 허용된 모든 종류를 다시 찾아 새 조각만 준다. 앞서 고른 종류나 검색어가 빗나갔을 때 쓴다."""
        seen, query = {c["chunk_id"] for c in candidates}, masked["body"].strip()[-tools.MAX_QUERY:]
        try:
            with transaction() as conn:
                groups = [documents(conn, scope.org_id, scope, job, kind, query) for kind in tools.allowed_doc_types(job)]
        except Exception as error:  # noqa: BLE001 - 덤으로 하는 찾기라, 실패하면 이미 쓴 답으로 끝낸다
            log.warning("자료 다시 찾기 실패 error_type=%s", type(error).__name__)
            return []
        return mask_nested(pick_candidates([[c for c in group if c["chunk_id"] not in seen] for group in groups]))

    with audit.incident_run(incident, "writer"):
        result = writing.write_answer(body, mask_nested(candidates), model("DOCUMENT"), model("CHECKER"),
                                      **answer.references(req, prompt_limits=True), today=answer.asked_on(req),
                                      who=who, reply_card=True, more=more)
    with transaction() as conn:
        current = requests.get_request(conn, scope.org_id, req["id"], lock=True)
        if (not current_input(conn, current, incident.input_version) or current["intent"] == "notice"
                or "urgent" in (current["risk_level"], current["urgency"])):
            return SkippedReply(item)
        try:
            result["evidence"] = _verify(conn, scope, job, result["evidence"])
        except ValueError:
            result = writing.fallback(result["trace"], writing.MISQUOTED)
    return _card(item, scope, req, result)


def _card(item, scope, req, result):
    payload = {k: result[k] for k in ("no_evidence", "conflict", "partial", "evidence", "check_result", "teacher_note")
               if k in result}
    if "previous_text" in req:
        payload["previous_text"] = req["previous_text"]
    payload.update(text=writing.card_text(result), check_attempts=max(0, result["check_result"]["attempt"] - 1))
    draft = CardDraft("reply_draft", item.work_type, payload, scope.child_id)
    return stopped(RoleResult(item, cards=(draft,)), answer_gap(payload))


def empty_target(conn, req, expected, *, reopened=False, dispatch_id=None):
    """요청 → 카드 순으로 잠금. 새 글로 열렸거나 시간 초과로 비어 있는 같은 편집판만 받는다."""
    org, rid = req["org_id"], req["id"]
    current = requests.get_request(conn, org, rid, lock=True)
    if current["status"] not in ("awaiting_review", "escalated") or current["risk_level"] == "urgent":
        return None
    card = cards.get_card(conn, org, expected["id"], lock=True)
    if (card["request_id"] != rid or card["version"] != expected["version"] or card["kind"] != "reply_draft"
            or card["status"] not in ("pending", "unassigned") or card["draft"].get("text")):
        return None
    if reopened:
        return card if redraft._reopened(card) else None
    if card["version"] == 1 and conn.scalar(text("""
        SELECT EXISTS (SELECT FROM events WHERE org_id=:org AND request_id=:rid
                       AND (card_id=:cid OR detail->>'dispatch_id'=:dispatch)
                       AND detail->>'handoff_reason'='ai_timeout')
    """), dict(org=org, rid=rid, cid=card["id"], dispatch=str(dispatch_id) if dispatch_id else None)):
        return card


def replace_reopened(conn, req, expected, result):
    card = empty_target(conn, req, expected, reopened=True)
    if not card:
        return None
    draft = card["draft"]
    draft.pop("teacher_note", None)
    if result.get("teacher_note"):
        draft["teacher_note"] = result["teacher_note"]
    reply = writing.card_text(result)
    if not reply:
        answer.save_legacy_metadata(conn, dict(card, check_result=result.get("check_result")))
        return None
    draft.pop("law_unchecked", None)
    draft.update(text=reply, no_evidence=result["no_evidence"], conflict=result["conflict"])
    return cards.save_legacy_redraft(conn, req, card, result)


def fill_late_draft(conn, incident, claim, card_id, version, draft):
    """20의 시간 초과 인계 뒤 같은 배정·카드·편집판의 빈칸에만 늦은 문안을 적용한다."""
    org, rid = incident.org_id, incident.source_id
    req = requests.get_request(conn, org, rid, lock=True)
    if (req["type"] not in RECLASSIFY_TYPES or req["urgency"] == "urgent" or req["intent"] == "notice"
            or draft.kind != "reply_draft" or not draft.payload.get("text") or draft.payload.get("conflict")
            or not current_input(conn, req, incident.input_version)):
        return False
    dispatch_id = claim.dispatch_id
    item = store.get_dispatch(conn, org, dispatch_id, lock=True)
    if item["attempt"] != claim.attempt or item["status"] not in ("done", "held", "failed"):
        return False
    if (item["incident_id"], item["source_kind"], item["source_id"], item["input_version"], item["work_type"]) != (
            incident.incident_id, "request", str(rid), incident.input_version, req["type"]):
        return False
    linked = [r for r in cards.reviews(conn, org, dispatch_id) if r["kind"] == "reply_draft"]
    if (draft.purpose != item["work_type"] or len(linked) != 1 or linked[0]["card_id"] != card_id
            or linked[0]["purpose"] not in (draft.purpose, "manual")):
        return False
    card = empty_target(conn, req, dict(id=card_id, version=version), dispatch_id=dispatch_id)
    if not card:
        return False
    request_input(conn, incident)
    payload = draft.payload.copy()
    evidence = _verify(conn, incident.scope, req["type"], payload.pop("evidence", []))
    if not evidence and (not payload.get("no_evidence") or payload.get("partial")):
        return False
    changes = dict(evidence=evidence, check_result=payload.pop("check_result"),
                   check_attempts=payload.pop("check_attempts", 0))
    cards.update_card(conn, org, card_id, version, dict(changes, draft=card["draft"] | payload))
    if cards.get_card(conn, org, card_id)["version"] != version + 1:
        return False
    if stop := answer_gap(payload):
        store.add_hold(conn, org, dispatch_id, Hold(HoldCode(stop.code), stop.reason))
    return True
