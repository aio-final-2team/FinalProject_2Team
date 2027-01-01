"""답변 담당. 감독이 조회한 자료와 접수 판을 확인하고 사람이 검토할 초안만 반환한다."""

from app.modules.memories.records import draft_run, dialogue_input, observed_model
from app.modules.memories.prompt_policy import dialogue as compact_dialogue
import logging
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import wraps

from sqlalchemy import text

from agents.compare.holds import answer_gap
from agents.graphs import answer as writing
from agents.graphs.gather import pick_candidates
from agents.graphs.search_audit import selected
from agents.graphs.role_tools import stopped
from agents.ask import SITES, About, Door
from agents.guardrails.sensitive import mask_nested
from agents.llm import ModelError, OpenAIModel, keep_trace
from app.core import users
from app.core.db import transaction
from app.core.memory_context import dialogue_window
from app.core.request_rules import RECLASSIFY_TYPES
from app.modules.cards import commands as cards
from app.modules.daily_notes import ports as notes
from app.modules.documents import answer, ports, private_reply, search, tools
from app.modules.documents.ports import calendar, documents, event_lines, forecast, law_article, meals, save_public_source
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Incident, RoleResult, WorkItem
from app.modules.orchestration.scope import build_scope
from app.modules.requests import ports as requests, redraft, supervisor
from app.modules.requests import audit

log = logging.getLogger(__name__)
EARLIER_MAX = 300  # 앞글은 질문이 가리키는 일을 알 만큼만 준다(글자 수)

__all__ = ["calendar", "documents", "event_lines", "forecast", "law_article", "meals", "save_public_source", "draft_answer"]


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


def answer_model(site, about):
    """A 답변은 다시 부르지 않고 감독에게 넘기는 모델로 같은 입구를 지나요."""
    return Door(site, about, model=_Model(SITES[site].role))


def legacy_answer(req, forecast=None):
    """기존 legacy 검색·인용·재작성은 그대로 실행하고 모델 의존성만 요청별로 가린다."""
    return answer.answer_for_request(req, forecast=forecast)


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


def earlier_text(conn, incident, item, req):
    """이 질문보다 앞에 보호자가 쓴 글. "그날 주차도 되나요?"가 무슨 날인지 알게 한다.
    접수가 보통 문의라고 적어 둔 조각만 준다. 투약·귀가·건강처럼 코드가 답하는 조각과 분류 기록이 없는 글은 뺀다.
    민원에는 민감 표시가 붙지 않아서 건강 이야기가 있어도 알 수 없으므로 모두 뺀다."""
    if not item.evidence_span or not item.evidence_span[0]:  # 맨 앞 질문이다
        return ()
    rows = conn.execute(text("""
        SELECT d.input_version=:version AND d.seq=:seq AND d.work_type=:job AS own,
               d.work_type,d.evidence_start,d.evidence_end,e.detail->'flags' AS flags
        FROM agent_dispatch d LEFT JOIN events e ON e.request_id=:rid AND e.action='assigned'
          AND e.detail->>'dispatch_id'=d.id::text AND e.detail ? 'flags'
        WHERE d.org_id=:org AND d.incident_id=:rid AND d.seq IS NOT NULL AND d.input_version<=:version
        ORDER BY d.evidence_start,d.evidence_end
    """), dict(org=incident.org_id, rid=incident.incident_id, version=incident.input_version,
               seq=item.seq, job=item.work_type)).mappings().all()

    def plain(row):
        flags = row["flags"] or {}
        return (row["work_type"] == "inquiry" and flags.get("risk_level") == "normal"
                and flags.get("urgency") != "urgent" and not flags.get("out_of_scope_kind") and not flags.get("by_hand")
                and flags.get("child_info", "missing") is None)

    size = len(req["body"])
    spans = [(plain(r), r["evidence_start"] or 0, size if r["evidence_end"] is None else r["evidence_end"])
             for r in rows if not r["own"]]
    masked, begin, asked = supervisor.safe_body(req["body"]), item.evidence_span[0], []
    for row in req["_memory_dialogue"]:  # 원문 위치는 메시지를 줄바꿈 하나로 이은 글 기준이다
        first = asked[-1][1] + 1 if asked else 0
        asked.append((first, first + len(row["body"]), row["sender_role"] == "parent"))
    found = []
    for ok, start, end in spans:
        if not ok or any(not other and a < end and start < b for other, a, b in spans):
            continue
        for a, b, parent in asked:
            piece = masked[max(a, start):min(b, end, begin)].strip() if parent else ""
            if piece and piece not in found:
                found.append(piece)
    # 앞 조각이 투약·하원이라 통째로 뺐어도, 이 질문이 기대는 말("1월 4일 개학날")은 알아야 엉뚱한 날을 답하지 않는다.
    for _, a, b in next(((r["flags"] or {}).get("leans_on") or () for r in rows if r["own"]), ()):
        if not any(masked[a:b] in piece for piece in found):
            found.append(masked[a:b])
    kept, left = [], EARLIER_MAX
    for piece in reversed(found):  # 가까운 글부터 담는다
        if left <= 0:
            break
        kept.insert(0, piece[-left:])
        left -= len(piece)
    return tuple(kept)


def read_earlier(conn, incident, item, req):
    """자료 찾기·쓰기·검사가 함께 볼 앞글을 정한다. 묶인 질문에 이미 받은 곁의 글은 그대로 두고 겹치지 않게 더한다."""
    beside = writing.related_questions.get()
    known = {piece.strip() for piece in beside}
    earlier = [piece for piece in earlier_text(conn, incident, item, req) if piece not in known]
    if earlier:
        names = ports.other_child_names(conn, req)
        writing.related_questions.set(tuple(supervisor.mask_request_names([*earlier, *beside], names)))


def keeps_related(draft):
    """초안 하나에서 정한 앞글이 다음 초안으로 넘어가지 않게 한다."""
    @wraps(draft)
    def run(*args):
        token = writing.related_questions.set(writing.related_questions.get())
        try:
            return draft(*args)
        finally:
            writing.related_questions.reset(token)
    return run


def _queries(body):
    """제안한 검색어가 없을 때만 현재 항목과 이어지는 앞글을 도구 길이 안에서 나눈다."""
    from agents.graphs.gather import MAX_CALLS
    from textwrap import wrap

    parts = wrap(body.strip(), width=tools.MAX_QUERY, break_on_hyphens=False)
    if related := writing.related_questions.get():
        # 긴 인사가 앞글이나 본문의 첫 용건을 밀어내지 않도록 각각 한 칸을 먼저 둔다.
        linked = wrap(" ".join((*related, body)), width=tools.MAX_QUERY, break_on_hyphens=False)
        parts[1:1] = linked[:1]
    return list(dict.fromkeys(parts))[:MAX_CALLS]


def _personal(conn, scope, sources, *, lock=False):
    """도구가 돌려준 개인 근거는 날짜와 참조 ID만 사용해 주인에게 다시 읽는다."""
    readers = {"daily_note": notes.daily_notes, "daily_record": notes.child_records, "care_request": notes.care,
               "photo_activity": notes.photo_activities}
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


def _by_day(chunks):
    """날마다 한 묶음. 후보 상한이 차도 묶음마다 하나씩 먼저 담겨 하루가 통째로 빠지지 않는다."""
    days = {}
    for chunk in chunks:
        days.setdefault(chunk[writing.PERSONAL[chunk["source"]][1]], []).append(chunk)
    return days.values()


def _unsearched(sources):
    """비어 있던 조회와 예보·법령은 원 자료를 찾아본 것이 아니다. 그것뿐이면 자료 찾기를 건너뛰지 않는다."""
    return all(("tool" in s and s["tool"] != "photo_activities") or s.get("doc_type") in ("law", "public_data") for s in sources)


def _school_only(sources):
    """접수 AI가 원 자료만 골랐나. 일정에서 날짜를 본 뒤 예보를 찾는 것처럼 이어 볼 일이 남았을 수 있다."""
    return bool(sources) and all(type(s.get("chunk_id")) is int and "doc_type" not in s for s in sources)


def _candidates(conn, scope, req, sources, care_days=()):
    """투약·귀가 조회는 코드가 쓴 상태 줄로 바꿔 담는다. 이 줄은 작성 AI에게 가지 않는다."""
    chunks = _searched(conn, scope, req, sources)
    if req["type"] != "inquiry" or not scope.child_id:
        return chunks
    photo_chunks = []
    for day in _photo_days(scope, req, sources):
        sent = notes.daily_notes(conn, scope.org_id, scope, day)
        if sent:
            photo_chunks.extend(c for c in sent if c not in chunks)
        else:
            photo_chunks.extend(notes.photo_activities(conn, scope.org_id, scope, day))
    selected_chunks = [*private_reply.care_chunks(conn, scope, sources, care_days), *writing.without_care(chunks)]
    return [*selected_chunks, *photo_chunks]


def _photo_days(scope, req, sources):
    if not scope.child_id or req["type"] != "inquiry":
        return []
    days = {date.fromisoformat(s["date"]) for s in sources if s.get("tool") == "photo_activities"}
    received = answer.asked_on(req) or scope.today
    return sorted(day for day in days if 0 <= (scope.today - day).days <= tools.RECORD_DAYS and day <= received)


def _photo_teacher_note(conn, scope, req, result, sources):
    if not result.get("no_evidence") or result.get("partial"):
        return
    count = 0
    for day in _photo_days(scope, req, sources):
        if notes.daily_notes(conn, scope.org_id, scope, day):
            continue
        if not notes.photo_activities(conn, scope.org_id, scope, day):
            count += len(notes.confirmed_photos(conn, scope.org_id, scope, day))
    if count:
        note = f"선생님이 확인한 이 아이 사진이 {count}장 있어요. 사진을 보고 답을 써 주세요."
        prefix = (result.get("teacher_note") or "").strip()
        prefix = prefix[:max(0, writing.NOTE_MAX - len(note) - bool(prefix))]
        result["teacher_note"] = " ".join(filter(None, (prefix, note)))


def _reread(row, sources):
    """현재 원문에 찾을 때의 점수와 날짜 사실을 잇는다. 기간으로만 찾은 조각은 받은 줄만 쓴다."""
    facts = list(dict.fromkeys(fact for source in sources for fact in source.get("day_lines", ())))
    only_days = all(source.get("day_lines") for source in sources)
    return dict(row, score=sources[-1].get("score", 1.0), **({"day_lines": facts} if facts else {}),
                **({"content": max((source["content"] for source in sources), key=len)} if only_days else {}))


def _searched(conn, scope, req, sources):
    job, org = req["type"], scope.org_id
    allowed, groups = tools.allowed_doc_types(job), []
    received = answer.asked_on(req) or scope.today
    # 2주 안의 쉬는 날은 묻지 않아도 답 쓰는 AI가 알고 있어야 그날 오라고 하지 않는다.
    closed = ports.closed_events(conn, org, scope, job, received, received + timedelta(days=14))
    if _unsearched(sources):
        groups = [documents(conn, org, scope, job, kind, query) for query in _queries(req["body"]) for kind in allowed]
        groups.append(ports.nearby(conn, org, scope, job, received))

    # 검색·달력 조각의 실제 종류와 본문은 등록된 자료에서만 가져온다.
    found = {}
    public = ("law",) if job == "complaint" else ("law", "public_data")
    for source in sources:
        ref = source.get("chunk_id", source.get("id"))
        if source.get("doc_type") in public:
            ref = save_public_source(conn, org, source)
        if type(ref) is int:
            found.setdefault(ref, []).append(source)
    rows = ports._chunks(conn, org, scope, (*allowed, *public), ids=list(found), for_reply=True) if found else []
    chunks = [_reread(row, found[row["chunk_id"]]) for row in rows]
    days = _by_day(_personal(conn, scope, sources)) if job == "inquiry" else ()
    result = pick_candidates([chunks, *days, *groups, closed])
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


def correction_fallback(name, before, after):
    return f"'{name}' 안내를 바로잡아요. 앞서 안내한 내용: {before} / 맞는 내용: {after}"


def correction_text(name, before, after, *, names=(), writer=None, checker=None, stats=None):
    """확정한 값만 쓰고 뜻은 답 검사 자리에서 확인한다. DB 밖에서 부른다."""
    prompt = (writing.PROMPTS / "correction.md").read_text(encoding="utf-8")
    data = dict(name=name, before=before, after=after)
    fallback = correction_fallback(name, before, after)
    stats = stats if stats is not None else {}
    stats.setdefault("failures", [])

    def call(model, mode, **extra):
        try:
            result = model.json(prompt, json.dumps(mask_nested(dict(data, mode=mode, **extra)), ensure_ascii=False))
            if result is None:
                stats["failures"].append(dict(stage=mode, kind="no_response"))
            return result
        except Exception as error:  # 장애 본문에는 원문이 있을 수 있어 종류만 남긴다
            cause = error.__cause__ or error
            kind = ("timeout" if isinstance(cause, TimeoutError) or "timeout" in type(cause).__name__.lower()
                    else f"http_{cause.status_code}" if getattr(cause, "status_code", None)
                    else "bad_format" if isinstance(error, ModelError) and error.format else "no_response")
            stats["failures"].append(dict(stage=mode, kind=kind))
            return None

    about = About(names)
    writer = observed_model(Door("답 쓰기", about, model=writer) if writer else answer_model("답 쓰기", about), role="writer")
    wrong = {}
    for attempt in range(2):
        result = call(writer, "write", **wrong)
        message = result.get("text") if isinstance(result, dict) else None
        if isinstance(message, str) and 0 < len(message.strip()) <= 1000:
            break
        if result is not None:
            stats["failures"].append(dict(stage="write", kind="bad_format"))
        if stats["failures"][-1]["kind"] != "bad_format":
            return fallback
        wrong = dict(wrong_cells=[["text", "1~1000자 문장이 필요해요", str(message)[:100]]])
    else:
        return fallback
    # 숫자 대조는 뜻 판정이 아니다. 이름 속 호차·층수는 입력 이름 그대로인 경우만 허용한다.
    numbers = lambda value: set(re.findall(r"\d+(?:[.,]\d+)*", value))
    # 앞서 안내한 날짜가 빠지면 보호자는 무엇이 바뀌었는지 모른다. 연도는 빼고 적어도 된다.
    dropped = {n for n in numbers(before) if len(n) < 4} - numbers(message)
    if name not in message or after not in message or dropped or numbers(message.replace(name, "")) - numbers(before + " " + after):
        stats["fallback"] = "source"
        return fallback
    checker = observed_model(Door("답 검사", about, model=checker) if checker else answer_model("답 검사", about), role="checker")
    checked = call(checker, "check", text=message)
    if not isinstance(checked, dict) or type(checked.get("answer")) is not bool:
        if checked is not None:
            stats["failures"].append(dict(stage="check", kind="bad_format"))
        return fallback
    return message.strip() if checked["answer"] is True else fallback


def _correction(incident, item, sources):
    """선택이 끝나고 보호자에게 보인 진 값을 바로잡을 때만 초안을 쓴다."""
    if incident.request_type or incident.scope.guardian_id or incident.source_kind not in ("event_check", "daily_note"):
        raise PermissionError("교직원 행사 점검만 정정할 수 있어요")
    check = next((s for s in sources if s.get("choice") in ("new", "old") and s.get("resolved_at")
                  and s.get("exposed") and s.get("name") and s.get("before") and s.get("after")), None)
    if not check:
        return SkippedReply(item)
    message = check.get("notice") or correction_text(check["name"], check["before"], check["after"])
    payload = dict(text=message, evidence_ids=check.get("evidence_ids", []))
    return RoleResult(item, cards=(CardDraft("reply_draft", "correction", payload),))


@draft_run("reply", "request")
@keeps_related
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
        whole = dict(req)
        names = ports.other_child_names(conn, req)
        req.update(body=body, type=job)
        if (private := writing.child_info.get()) and scope.child_id:
            result = private_reply.reply(conn, scope, req, *private, sources)
            return _card(item, scope, req, result)
        read_earlier(conn, incident, item, whole)
        masked = dict(req, body=supervisor.mask_request_names(body, names))
        # 담당이 원 자료나 아이 기록을 하나도 못 모았으면 legacy처럼 자료 찾는 AI가 검색어(날짜 포함)를 정한다. 모델은 트랜잭션 밖에서 부른다.
        # 원 자료만 골랐으면 그 자료를 보고 더 찾을 것이 있는지 이어서 정한다.
        school = _school_only(sources)
        gather_first = (school or _unsearched(sources)) and writing.gather_on()
        candidates = None if gather_first else _candidates(conn, scope, masked, sources)

    who = answer.request_who(req)

    about = About(names, answer.protected_names(who))

    def model(site):
        return observed_model(answer_model(site, about), role="checker" if site == "답 검사" else "writer")

    if gather_first:
        from agents.graphs.gather import gather

        # 못 모으면(None·빈 목록) 아래에서 질문 원문 고정 검색으로 간다. 모은 조각은 등록 자료에서 다시 읽는다.
        # 담당이 이미 조회한 질문이면 아이 기록은 그 결과로 끝낸다. 다른 날 기록이나 돌봄 신청을 새로 열지 않는다.
        reader = dict(masked, child_id=None) if sources and not school else masked
        with audit.incident_run(incident, "gather"):
            box = tools.RequestToolbox(reader, photo=True)
            found = gather(masked["body"], box,
                           Door("자료 찾기", about),
                           today=answer.asked_on(req), who=who, empty=writing.empty_reads.get() or (),
                           found=sources if school else ())
        sources = [*sources, *(found or ()), *(dict(tool="photo_activities", date=str(d)) for d in box.photo_days or ())]
        with transaction() as conn:
            candidates = _candidates(conn, scope, masked, sources, box.care_days)

    def more():
        """질문 글로 이 업무에 허용된 모든 종류를 다시 찾아 새 조각만 준다. 앞서 고른 종류나 검색어가 빗나갔을 때 쓴다."""
        seen = {c["chunk_id"] for c in candidates}
        try:
            with transaction() as conn:
                found = [(query, documents(conn, scope.org_id, scope, job, kind, query, limit=search.POOL))
                         for query in _queries(masked["body"]) for kind in tools.allowed_doc_types(job)]
            if found:
                with ThreadPoolExecutor(min(4, len(found)), thread_name_prefix="more-reorder") as pool:
                    groups = list(pool.map(keep_trace(lambda pair: search.reorder(scope.org_id, pair[0], pair[1], 8)), found))
            else:
                groups = []
        except Exception as error:  # noqa: BLE001 - 덤으로 하는 찾기라, 실패하면 이미 쓴 답으로 끝낸다
            log.warning("자료 다시 찾기 실패 error_type=%s", type(error).__name__)
            return []
        return writing.masked_candidates(pick_candidates([[c for c in group if c["chunk_id"] not in seen] for group in groups]))

    with audit.incident_run(incident, "writer"):
        result = writing.write_answer(body, writing.masked_candidates(candidates), model("답 쓰기"), model("답 검사"),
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
        _photo_teacher_note(conn, scope, req, result, sources)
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
