"""예약·녹취 또는 담임 지시마다 한 번만 등록한다. 상세 메모는 담임이 열 때 조립한다."""

import json
import logging
from dataclasses import replace
from datetime import date, datetime, timedelta
from hashlib import sha256
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from agents import consultations
from agents.guardrails.sensitive import mask_sensitive
from app.api.schemas.consultation_notes import ConsultationContent
from app.core import access_log, config, consultation_notes, users
from app.core.db import transaction
from app.core.schedule import KST
from app.modules.consents import consents
from app.modules.consultations import audit, bookings, commands, notes, ports
from app.modules.consultations.notes import save_summary as save_summary
from app.modules.daily_notes import ports as records
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, Incident, RoleResult, WorkItem
from app.modules.orchestration.scope import build_scope
from app.modules.requests.ports import get_request
from app.modules.requests import ports as requests


RECENT_CONSULT = timedelta(days=30)  # 이보다 가까운 상담 뒤만 보면 견줄 앞 모습이 없어 학기 처음부터 읽는다


def _scope(conn, org, booking_id, *, booking_only=False):
    booking = conn.execute(text("""
        SELECT request_id,teacher_id FROM consultation_bookings
        WHERE org_id=:org AND id=:id AND status='confirmed'
    """), dict(org=org, id=booking_id)).one_or_none()
    if not booking and not booking_only:
        # 담임 지시는 예약 대신 감독이 기록한 원래 배정으로 다시 검사한다.
        from app.modules.orchestration.staff_instructions import preparation_scope
        return preparation_scope(conn, org, booking_id)
    teacher = users.get_user(booking.teacher_id, conn) if booking else None
    if not teacher or teacher.role != "teacher":
        raise PermissionError("담임의 확정 예약이 필요해요")
    req = get_request(conn, org, booking.request_id)
    if req["type"] != "consultation" or not req["child_id"]:
        raise PermissionError("상담 대상이 없어요")
    return build_scope(conn, org, teacher, classroom_id=req["classroom_id"], child_id=req["child_id"])


def _same_target(conn, org, booking_id, scope):
    # 현재 담당 권한은 다시 검사하고, 사건의 기준일만 유지한다.
    return replace(_scope(conn, org, booking_id, booking_only=True), today=scope.today) == scope


def enqueue(conn, org_id, booking_id, *, note_id=None):
    scope = _scope(conn, org_id, booking_id, booking_only=True)
    kind = "consult_summary" if note_id else "consult_prep"
    key = note_id or booking_id
    incident = Incident(org_id, key, kind, key, 1, None, scope, str(key))
    return store.enqueue(conn, org_id, incident)


def book_slot(conn: Connection, org_id: UUID, request_id: UUID, slot_id: int, confirmed_by: UUID,
              mode: str = "in_person") -> UUID:
    """A의 사람 예약 버튼에서 같은 트랜잭션에 준비를 등록한다."""
    booking = commands.book_slot(conn, org_id, request_id, slot_id, confirmed_by, mode)
    # 원장 인계로 받은 예약 권한은 원래 반의 비공개 기록 열람권을 포함하지 않는다.
    if get_request(conn, org_id, request_id)["classroom_id"] in users.classroom_ids_of(confirmed_by, connection=conn):
        enqueue(conn, org_id, booking)
    return booking


def hand_over(conn, org_id, request_id, teacher_id):
    """앞으로 할 확정 상담과 그 준비를 새 담임에게 함께 넘긴다."""
    booking = bookings.hand_over(conn, org_id, request_id, teacher_id)
    # 반 밖 선생님에게는 예약만 넘긴다(book_slot과 같은 까닭). 그 반에 들어오면 joined가 준비를 준다.
    if booking and get_request(conn, org_id, request_id)["classroom_id"] in users.classroom_ids_of(teacher_id, connection=conn):
        _give(conn, org_id, request_id, booking, teacher_id)


def joined(conn, org_id, classroom_id, teacher_id):
    """반 밖에서 상담만 맡고 있던 선생님이 그 반에 들어오면 그 상담의 준비도 준다."""
    for booking, request_id in bookings.upcoming(conn, org_id, classroom_id, teacher_id):
        _give(conn, org_id, request_id, booking, teacher_id)


def _give(conn, org_id, request_id, booking, teacher_id):
    from app.modules.cards import reviews

    if store.started_design(conn, "request", request_id) != "a":
        return
    enqueue(conn, org_id, booking)
    store.hand_over_prep(conn, org_id, booking, teacher_id)
    reviews.hand_over_prep(conn, org_id, booking, teacher_id,
                           {"summary": _summary(_memo(conn, org_id, _scope(conn, org_id, booking), booking),
                                                datetime.now(KST).date())})


def _check(incident, item, kind):
    scope = incident.scope
    if (item.work_type != kind or incident.source_kind != kind or incident.input_version != 1
            or scope.guardian_id or not scope.teacher_id or scope.teacher_id != scope.actor_id):
        raise PermissionError("담임 전용 상담 업무예요")


@access_log.audit_memo
def private_memo(conn, org_id, user, booking_id):
    scope = _scope(conn, org_id, booking_id)
    if not user or user.id != scope.teacher_id or user.org_id != org_id or user.role != "teacher" or not user.is_active:
        raise PermissionError("예약 담임만 열 수 있어요")
    return _memo(conn, org_id, scope, booking_id)


def _memo(conn, org_id, scope, booking_id):
    history = ports.consult_history(conn, org_id, scope)
    if not any(b["id"] == booking_id for b in history):
        current = conn.execute(text("""
            SELECT id,request_id,lower(period) AS start,upper(period) AS end,status,expected_end_at
            FROM consultation_bookings WHERE org_id=:org AND id=:id AND teacher_id=:teacher AND status='confirmed'
        """), dict(org=org_id, id=booking_id, teacher=scope.teacher_id)).mappings().one_or_none()
        # 담임 지시는 예약 없이 등록되므로 예약 기록이 있을 때만 맨 앞에 둔다.
        if current:
            history.insert(0, dict(current))
    evidence = []
    for booking in history:
        key = booking["id"]
        evidence.append(dict(source="consultation_booking", booking_id=str(key),
                             title="상담 예약", status=booking["status"],
                             content=f"{booking['start'].astimezone(KST).isoformat()} ~ "
                                     f"{booking['end'].astimezone(KST).isoformat()} · {booking['status']}"
                                     + (f" · 변경 종료 {booking['expected_end_at'].astimezone(KST).isoformat()}"
                                        if booking["expected_end_at"] else "")))
        if key != booking_id:
            for summary in notes.confirmed_summaries(conn, org_id, scope.teacher_id, [key]):
                if summary:
                    evidence.append(dict(source="consultation_summary", booking_id=str(key),
                                         title="이전 확정 상담", content=summary))
        for message in requests.consult_messages(conn, org_id, booking["request_id"]):
            if 0 <= (scope.today - message["created_at"].astimezone(KST).date()).days <= records.DAYS_BEFORE:
                evidence.append(dict(source="consultation_message", request_id=str(booking["request_id"]),
                                     message_id=str(message["id"]), title="상담 일정 대화",
                                     content=f"{message['created_at'].astimezone(KST).isoformat()} · {message['body']}"))
    observations = records.record_history(conn, org_id, scope)
    evidence.extend(observations)
    for offset in range(records.DAYS_BEFORE + 1):
        evidence.extend(records.care(conn, org_id, scope, scope.today - timedelta(days=offset)))
    evidence = records._masked(conn, dict(org=org_id, child=scope.child_id), evidence)
    summaries = [e["content"] for e in evidence if e["source"] == "consultation_summary"]
    return dict(summaries=summaries, observations=[r["content"] for r in observations], evidence=evidence,
                since=str(scope.today - timedelta(days=records.DAYS_BEFORE)), until=str(scope.today))


def semester_start(day):
    """1학기는 3월 1일, 2학기는 9월 1일에 시작한다. 1·2월은 지난해 2학기다."""
    return date(day.year, 3, 1) if 3 <= day.month < 9 else date(day.year - (day.month < 3), 9, 1)


def _story(conn, org_id, scope, booking_id):
    """지난 상담 다음 날부터 보낸 알림장의 이 아이 이야기."""
    held = [b["start"].astimezone(KST).date() for b in ports.consult_history(conn, org_id, scope)
            if b["id"] != booking_id and b["status"] != "cancelled" and b["end"] < datetime.now(KST)]
    since = semester_start(scope.today)
    if held and scope.today - max(held) > RECENT_CONSULT:
        since = max(held) + timedelta(days=1)
    return [dict(date=r["date"], text=r["content"]) for r in records.child_story(conn, org_id, scope, since)]


def open_memo(user, key, find=True):
    """담임이 준비를 열 때 메모와 지난 알림장, 그동안 달라진 것을 함께 준다.

    달라진 것은 담임 본인만 보는 이 준비의 검토안에 문장과 근거 날짜만 둔다. 원문은 열 때마다 알림장에서 읽어
    고치거나 내린 글이 남지 않는다. 알림장이 그대로면 AI를 다시 부르지 않는다. None은 AI가 답하지 못한 것이다.
    find가 거짓이면 AI를 부르지 않고 저장한 것만 준다. 화면이 지난 알림장부터 먼저 보일 때 쓴다."""
    org = user.org_id
    with transaction() as conn:
        scope = _scope(conn, org, key)
        review = conn.execute(text("""
            SELECT r.id,r.payload->'changes' AS changes,c.display_name FROM agent_reviews r
            JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id)
            JOIN children c ON (c.org_id,c.id)=(r.org_id,r.child_id)
            WHERE r.org_id=:org AND d.source_id=:key AND r.purpose='consult_prep' AND r.child_id=:child AND r.assignee_id=:user
        """), dict(org=org, key=str(key), child=scope.child_id, user=user.id)).one_or_none()
        if scope.teacher_id != user.id or not review:
            raise PermissionError("이 담임의 상담 준비가 아니에요")
        memo, lines = _memo(conn, org, scope, key), _story(conn, org, scope, key)
    seen = sha256(json.dumps(lines, ensure_ascii=False).encode()).hexdigest()
    if review.changes and review.changes["seen"] == seen:
        return dict(memo, notes=lines, changes=review.changes["items"])
    if not find:
        return dict(memo, notes=lines, changes=None)
    try:
        with audit.changes_run(org, scope.child_id, key):
            found = consultations.changes(lines, review.display_name)
    except Exception as error:  # 못 찾아도 지난 알림장은 보여 준다. 다음에 열 때 다시 찾는다.
        logging.getLogger(__name__).warning("consult_changes failed: %s", type(error).__name__)
        return dict(memo, notes=lines, changes=None)
    from app.modules.cards import reviews

    with transaction() as conn:
        reviews.save_changes(conn, org, review.id, dict(seen=seen, items=found))
    return dict(memo, notes=lines, changes=found)


def memo_reason(memo):
    """조회한 담임에게만 표시하며 공용 검토표에는 저장하지 않는다."""
    lines = [f"상담 준비 · 관찰·돌봄 조회 {memo['since']} ~ {memo['until']}"]
    for evidence in memo["evidence"]:
        key = next(evidence[k] for k in ("message_id", "record_id", "booking_id", "request_id") if k in evidence)
        lines.append(f"{evidence['title']} [{evidence['source']}:{key}] {evidence['content']}")
    return "\n".join(lines)


def consult_prep(incident: Incident, item: WorkItem) -> RoleResult:
    _check(incident, item, "consult_prep")
    with transaction() as conn:
        scope = incident.scope
        current = _scope(conn, incident.org_id, incident.source_id)
        if replace(current, today=scope.today) != scope:
            raise PermissionError("상담 준비 대상이 달라요")
        return preparation_review(conn, incident, item)


def _summary(memo, day):
    today = sum(e["source"] == "daily_record" and e["record_date"] == str(day) for e in memo["evidence"])
    return f"상담 준비 · 이전 확정 기록 {len(memo['summaries'])}건 · 오늘 관찰 {today}건"


def preparation_review(conn, incident, item):
    scope = incident.scope
    summary = _summary(_memo(conn, incident.org_id, scope, incident.source_id), scope.today)
    return RoleResult(item, (CardDraft("director_report", "consult_prep", {"summary": summary}, scope.child_id),))


def text_draft(transcript, day, *, mock=False, names=(), who=None):
    transcript = mask_sensitive(transcript)
    content = consultations.summarize(transcript, stub=mock or config.settings.consultation_analyzer == "stub", day=day, names=names, who=who)
    return dict(transcript=transcript, content=ConsultationContent.model_validate(content).model_dump(mode="json"))


def save_text(conn, event, dispatch_id, draft):
    conn.execute(text("""
        INSERT INTO consultation_notes (id,org_id,dispatch_id,created_by,status,content,ai_original)
        VALUES (:id,:org,:dispatch,:teacher,'draft',CAST(:content AS jsonb),CAST(:draft AS jsonb))
    """), dict(id=event.source_id, org=event.org_id, dispatch=dispatch_id, teacher=event.scope.teacher_id,
               content=json.dumps(draft["content"]), draft=json.dumps(draft)))


def text_summary(conn, org, scope, key):
    note = conn.execute(text("""
        SELECT status,content FROM consultation_notes WHERE org_id=:org AND id=:id AND created_by=:teacher
          AND booking_id IS NULL AND status='draft' AND created_at>=clock_timestamp()-:keep
    """), dict(org=org, id=key, teacher=scope.teacher_id, keep=notes.KEEP)).mappings().one_or_none()
    if not note:
        raise PermissionError("상담 초안이 없어요")
    return dict(note)


def summary_review(incident, item):
    return RoleResult(item, (CardDraft("consult_summary", "consult_summary", {}, incident.scope.child_id,
                                       consultation_note_id=incident.source_id),))


def summarize_consultation(incident: Incident, item: WorkItem) -> RoleResult:
    _check(incident, item, "consult_summary")
    org, key, scope = incident.org_id, incident.source_id, incident.scope
    with transaction() as conn:
        note = notes.recording(conn, org, key, scope.teacher_id)
        booking = note["booking_id"]
        if booking is None:
            from app.modules.orchestration.staff_instructions import preparation_scope
            current = preparation_scope(conn, org, key, "consult_summary")
            if replace(current, today=scope.today) != scope:
                raise PermissionError("상담 대상이 달라요")
            return summary_review(incident, item)
        if not _same_target(conn, org, booking, scope):
            raise PermissionError("녹취 대상이 달라요")
        # 업로드 뒤 보호자가 동의를 거둘 수 있어 모델에 보내기 직전에 지금 동의를 다시 읽어요.
        problem = consultation_notes.consent_problem(notes.booking_guardian(conn, org, booking),
                                                     lambda user: consents._get(conn, user)["complete"])
        who = audit.situation_card(conn, org, scope.child_id, scope.classroom_id, booking)
    if note["status"] == "pending":
        if problem:
            notes.finish(note, status="failed", ai_original=None, content=None, failure_reason=problem)
            raise PermissionError(problem)
        try:
            note.update(org_id=org, child_id=scope.child_id, who=who, trace_id=incident.trace_id)
            draft = consultation_notes.analyze(note, check_injection=True)
            with transaction() as conn:
                if not _same_target(conn, org, booking, scope):
                    raise PermissionError("담임이 바뀌었어요")
                save_summary(conn, org, booking, dict(draft, id=key, created_by=scope.teacher_id))
        except consultation_notes.SummaryFailed as exc:
            notes.finish(note, **exc.saved)
            raise
        except Exception as exc:
            notes.finish(note, status="failed", ai_original=None, content=None,
                         failure_reason=f"음성 분석 실패: {type(exc).__name__}. 음성을 다시 올려 주세요.")
            raise
    return summary_review(incident, item)
