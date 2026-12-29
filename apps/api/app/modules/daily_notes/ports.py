"""아이 한 명의 허용된 날짜 근거를 읽는다. 관찰은 교사가 검토할 초안에만 사용한다."""

from dataclasses import replace
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from agents.graphs.answer import activity_chunk, note_chunk, record_chunk
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_sensitive
from app.api.labels import parent_label
from app.core import users
from app.core.care import care_line, care_view
from app.core.errors import ApiError
from app.core.memory_rules import mask_child_names
from app.modules.daily_notes.care_service import care_changed, prepare_care, review_care
from app.modules.documents.tools import DAYS_BEFORE, RECORD_DAYS
from app.modules.orchestration.interfaces import Scope
from app.modules.orchestration.scope import build_scope
from app.modules.requests import ports as requests

__all__ = ["child_records", "child_story", "daily_notes", "care", "care_answers", "care_changed", "prepare_care", "review_care",
           "confirmed_photos", "photo_activities"]


def _target(conn, org_id, scope, day):
    if scope.org_id != org_id or not scope.child_id or not 0 <= (scope.today - day).days <= RECORD_DAYS:
        raise PermissionError("아이 또는 날짜 범위 밖이에요")
    user = users.get_user(scope.actor_id, conn)
    if not user or (user.id if user.role == "parent" else None) != scope.guardian_id:
        raise PermissionError("개인 근거 조회 주체가 달라요")
    build_scope(conn, org_id, user, classroom_id=scope.classroom_id, child_id=scope.child_id)
    return dict(org=org_id, room=scope.classroom_id, child=scope.child_id, day=day)


def _masked(conn, target, chunks):
    if not chunks:
        return []
    from app.modules.documents.ports import other_child_names

    others = other_child_names(conn, dict(org_id=target["org"], child_id=target["child"]))
    result = []
    for chunk in chunks:
        # 투약·귀가 요청은 AI에게 가지 않는다. 의심 글이라고 빼면 '요청이 없어요'라는 틀린 답이 된다.
        if not chunk or chunk["source"] != "care_request" and suspicious_chunk(chunk["content"]):
            continue
        for key in ("quote", "content", "line"):
            if key in chunk:
                chunk[key] = mask_sensitive(mask_child_names(chunk[key], others))
        result.append(chunk)
    return result


def child_records(conn: Connection, org_id: UUID, scope: Scope, day: date, *, lock: bool = False) -> list[dict]:
    """저장 재검증은 호출자의 커밋·롤백까지 관찰 수정과 삭제를 막는다."""
    target = _target(conn, org_id, scope, day)
    return _record_range(conn, target, day, limit=3, lock=lock)


def record_history(conn: Connection, org_id: UUID, scope: Scope) -> list[dict]:
    """상담 비교용 관찰은 허용된 14일 안에서 건수로 자르지 않는다."""
    since = scope.today - timedelta(days=DAYS_BEFORE)
    target = _target(conn, org_id, scope, since)
    return _record_range(conn, dict(target, day=scope.today), since)


def _record_range(conn, target, since, *, limit=None, lock=False):
    rows = conn.execute(text("""
        SELECT id,note_date,body FROM daily_records
        WHERE org_id=:org AND classroom_id=:room AND child_id=:child
          AND note_date BETWEEN :since AND :day AND deleted_at IS NULL
        ORDER BY note_date DESC,created_at DESC,id LIMIT :limit
    """ + (" FOR SHARE" if lock else "")), dict(target, since=since, limit=limit))
    return _masked(conn, target, [record_chunk(r.id, r.note_date, r.body) for r in rows])


def daily_notes(conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[dict]:
    target = _target(conn, org_id, scope, day)
    rows = conn.execute(text("""
        SELECT n.id,n.content FROM daily_notes n JOIN daily_note_inputs i ON (i.id,i.org_id)=(n.input_id,n.org_id)
        WHERE n.org_id=:org AND i.classroom_id=:room AND n.child_id=:child AND n.note_date=:day AND n.status='sent'
    """), target)
    return _masked(conn, target, [note_chunk(r.id, day, r.content) for r in rows])


def child_story(conn: Connection, org_id: UUID, scope: Scope, since: date) -> list[dict]:
    """보낸 알림장에서 이 아이에 대해 쓴 줄만 날짜순으로 읽는다. 반 전체 활동·식단·요청 줄은 빼요."""
    target = _target(conn, org_id, scope, scope.today)
    rows = conn.execute(text("""
        SELECT n.note_date,n.content FROM daily_notes n JOIN daily_note_inputs i ON (i.id,i.org_id)=(n.input_id,n.org_id)
        WHERE n.org_id=:org AND i.classroom_id=:room AND n.child_id=:child AND n.status='sent'
          AND n.note_date BETWEEN :since AND :day ORDER BY n.note_date
    """), dict(target, since=since))
    return _masked(conn, target, story_lines((r.note_date, r.content) for r in rows))


def story_lines(notes):
    found = ((day, " ".join(item["value"].strip() for item in content["items"]
                            if item["key"] == "child" and item.get("value"))) for day, content in notes)
    return [dict(source="daily_note", date=str(day), content=line) for day, line in found if line]


def confirmed_photos(conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[UUID]:
    _target(conn, org_id, scope, day)
    if not scope.teacher_id:
        return []
    from app.modules.photos.ports import child_photos

    teacher_scope = replace(scope, actor_id=scope.teacher_id, guardian_id=None)
    try:
        photos = child_photos(conn, org_id, teacher_scope, day)
    except (PermissionError, ApiError):
        return []
    return [photo["id"] for photo in photos if photo["confirmed"]]


def photo_activities(conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[dict]:
    target = _target(conn, org_id, scope, day)
    photo_ids = confirmed_photos(conn, org_id, scope, day)
    if not photo_ids:
        return []
    confirmed = {str(photo_id) for photo_id in photo_ids}
    rows = conn.execute(text("""
        SELECT activity_items FROM daily_note_inputs
        WHERE org_id=:org AND classroom_id=:room AND note_date=:day
    """), target).scalars().all()
    chunks, used = [], set()
    for items in rows:
        for item in items or ():
            if not isinstance(item, dict) or not item.get("confirmed") or not isinstance(item.get("text"), str):
                continue
            linked = [*item.get("photo_ids", ()), item.get("cover_photo_id")]
            photo_id = next((str(pid) for pid in linked if pid and str(pid) in confirmed and str(pid) not in used), None)
            if not photo_id:
                continue
            used.add(photo_id)
            chunks.append(activity_chunk(photo_id, day, item["text"]))
    return _masked(conn, target, chunks)


def care(conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[dict]:
    target = _target(conn, org_id, scope, day)
    chunks = []
    for row in reversed(requests.care_requests(conn, org_id, scope, day)[-5:]):
        kind, quote = row["type"], row["body"].strip()
        if not quote:
            continue
        state = care_view(row["care_history"], kind, row["care_detail"])
        chunks.append(_care_chunk(row, day, quote, state["cancelled_by_parent"], state["result_line"]))
    return _masked(conn, target, chunks)


def care_answers(conn: Connection, org_id: UUID, scope: Scope, day: date, kind: str) -> list[dict]:
    """그날 그 종류 요청마다 코드가 쓴 상태 줄. 하나도 없으면 없다는 줄 하나를 돌려준다."""
    found = [chunk for chunk in care(conn, org_id, scope, day) if chunk["type"] == kind]
    return found or [dict(chunk_id=None, source="care_request", content="", score=1.0, line=care_line(kind, day, None))]


def _care_chunk(row, day, quote, cancelled, result=None):
    from app.modules.documents.answer import CARE_TITLES

    kind = row["type"]
    status = parent_label(row["status"], kind, None, cancelled_by_parent=cancelled)
    return dict(chunk_id=None, source="care_request", request_id=str(row["id"]), request_date=str(day),
                title=f"{day.month}월 {day.day}일 {CARE_TITLES[kind]}", quote=quote,
                content=f"{quote} (처리: {status})", score=1.0, type=kind,
                line=care_line(kind, day, row["status"], name=(row["care_detail"] or {}).get("medication_name"),
                               cancelled=cancelled, result=result))


def legacy_care(conn, req, days):
    from app.modules.documents.ports import other_child_names

    day, = days
    rows = requests.legacy_care_requests(conn, req, day)
    others = other_child_names(conn, req) if rows else []
    chunks = []
    for row, cancelled in rows:
        quote = mask_sensitive(mask_child_names(row["body"] or "", others)).strip()
        if quote and not suspicious_chunk(quote):
            chunk = _care_chunk(row, day, quote, cancelled)
            chunks.append({**chunk, "line": mask_sensitive(mask_child_names(chunk["line"], others))})
    return chunks


def legacy_records(connection, req, days):
    from app.modules.documents.ports import other_child_names

    rows = connection.execute(text("""
        SELECT id,note_date,body FROM (
            SELECT r.id,r.note_date,r.body,r.created_at,
                   row_number() OVER (PARTITION BY r.note_date ORDER BY r.created_at DESC,r.id) AS n
            FROM daily_records r
            WHERE r.org_id=:org AND r.child_id=:child AND r.deleted_at IS NULL
              AND r.note_date=ANY(CAST(:days AS date[]))
              AND EXISTS (SELECT 1 FROM child_guardians g WHERE (g.org_id,g.child_id,g.user_id)=(:org,:child,:parent))
        ) picked WHERE n<=3 ORDER BY note_date DESC,created_at DESC,id
    """), {"org": req["org_id"], "child": req["child_id"], "parent": req["requester_id"],
           "days": sorted(days)}).mappings().all()
    others = other_child_names(connection, req) if rows else []
    return [chunk for row in rows
            if (chunk := record_chunk(row["id"], row["note_date"], mask_child_names(row["body"], others)))]


def legacy_notes(conn, req, days):
    if not days:
        return []
    target = dict(org=req["org_id"], child=req["child_id"], parent=req["requester_id"], since=days[-1], today=days[0])
    rows = conn.execute(text("""
        SELECT n.id,n.note_date,n.content FROM daily_notes n
        WHERE n.org_id=:org AND n.child_id=:child AND n.status='sent' AND n.note_date BETWEEN :since AND :today
          AND EXISTS (SELECT 1 FROM child_guardians g WHERE (g.org_id,g.child_id,g.user_id)=(:org,:child,:parent))
        ORDER BY n.note_date DESC,n.id LIMIT 3
    """), target)
    return _masked(conn, target, [note_chunk(r.id, r.note_date, r.content) for r in rows])
