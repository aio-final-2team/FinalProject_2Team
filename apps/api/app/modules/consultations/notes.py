"""예약 잠금으로 담임 권한·초안 변경을 지키고, 모델 호출 전 잠금을 풀어요."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import json
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.api.schemas.consultation_notes import ConsultationContent
from app.core import config
from app.core.constants import CONSULTATION_DRAFT_KEEP_DAYS
from app.modules.consultations import audit
from app.modules.consultations.video import _booking
from app.modules.orchestration import store
from app.modules.requests.events import record

is_mock = False
JSON_FIELDS = ("ai_original", "content")
KEEP = timedelta(days=CONSULTATION_DRAFT_KEEP_DAYS)


def guardian(connection, org_id, request_id):
    """상담을 요청한 보호자가 지금 AI 처리에 동의했으면 그 보호자를 돌려줘요. 업로드와 분석 직전이 같이 써요."""
    row = connection.execute(text("""
            SELECT p.id,p.org_id,p.role FROM requests r
            JOIN child_guardians g ON (g.org_id,g.child_id,g.user_id)=(r.org_id,r.child_id,r.requester_id)
            JOIN users p ON (p.org_id,p.id)=(g.org_id,g.user_id)
            JOIN user_consents c ON (c.org_id,c.user_id)=(p.org_id,p.id)
            WHERE r.id=:request AND r.org_id=:org AND p.role='parent'
              AND c.item='ai_processing' AND c.terms_version=:version
    """), {"request": request_id, "org": org_id, "version": CONSENT_VERSION}).mappings().one_or_none()
    return SimpleNamespace(**row) if row is not None else None


def child_guardians(connection, org_id, child_id):
    """지금 AI 처리에 동의한 그 아이의 보호자들이에요."""
    return [SimpleNamespace(**row) for row in connection.execute(text("""
            SELECT p.id,p.org_id,p.role FROM child_guardians g JOIN users p ON (p.org_id,p.id)=(g.org_id,g.user_id)
            JOIN user_consents c ON (c.org_id,c.user_id)=(p.org_id,p.id)
            WHERE g.org_id=:org AND g.child_id=:child AND p.role='parent'
              AND c.item='ai_processing' AND c.terms_version=:version ORDER BY p.id
    """), {"org": org_id, "child": child_id, "version": CONSENT_VERSION}).mappings()]


def booking_guardian(connection, org_id, booking_id):
    request_id = connection.scalar(text("SELECT request_id FROM consultation_bookings WHERE id=:id AND org_id=:org"),
                                   {"id": booking_id, "org": org_id})
    return guardian(connection, org_id, request_id)


def guardian_of(note):
    """분석 직전에 상담을 요청한 보호자가 지금 AI 처리에 동의했으면 그 보호자를 돌려줘요."""
    with transaction() as connection:
        return booking_guardian(connection, note["org_id"], note["booking_id"])


def other_child_names(note):
    """분석 모델에 보내는 글에서 가릴, 이 상담 아이 말고 다른 아이들의 이름이에요."""
    from app.modules.documents.ports import other_child_names as names
    with transaction() as connection:
        return names(connection, dict(org_id=note["org_id"], child_id=note["child_id"]))


@contextmanager
def edit(user, booking_id, *, for_upload=False):
    with transaction() as connection:
        booking = _booking(connection, user, booking_id)
        row = connection.execute(text("SELECT * FROM consultation_notes WHERE booking_id=:id FOR UPDATE"),
                                 {"id": booking_id}).mappings().one_or_none()
        original = dict(row) if row else None
        box = {"note": deepcopy(original)}
        if for_upload:
            box["booking"] = booking
            box["guardian"] = guardian(connection, user.org_id, booking["request_id"])
            box["guardian_ai_consent"] = box["guardian"] is not None
        yield box
        if "recording_started_at" in box:
            since = box["recording_started_at"]
            connection.execute(text("UPDATE consultation_bookings SET recording_started_at=:since WHERE id=:id"),
                               {"id": booking_id, "since": since})
            record(connection, {"id": booking["request_id"], "org_id": user.org_id}, "consultation_recording_changed",
                   actor_type="user", actor_id=user.id, booking_id=str(booking_id), recording=since is not None)
        if box["note"] != original:
            note = box["note"]
            fields = list(note)
            values = [f"CAST(:{f} AS jsonb)" if f in JSON_FIELDS else f":{f}" for f in fields]
            updates = ",".join(f"{f}=excluded.{f}" for f in fields if f != "booking_id")
            connection.execute(text(f"INSERT INTO consultation_notes ({','.join(fields)}) VALUES ({','.join(values)}) "
                                    f"ON CONFLICT (booking_id) DO UPDATE SET {updates}"),
                               {k: json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS and v is not None else v for k, v in note.items()})
            audit.note_changed(connection, user, booking, original, note)

            if config.settings.agent_design == "a" and note["status"] == "pending" and (
                    not original or original["id"] != note["id"]):
                from .preparation import enqueue
                enqueue(connection, user.org_id, booking_id, note_id=note["id"])


def continuing(note_id):
    """이어 녹음한 뒷부분을 정리할 차례인 기록인지 읽어요."""
    with transaction() as connection:
        return connection.scalar(text("SELECT ai_original ? 'adding' FROM consultation_notes WHERE id=:id"), {"id": note_id})


def claim(note_id):
    with transaction() as connection:
        # 이어 녹음한 뒷부분은 앞부분 초안을 둔 채로 처리한다. 감독은 앞부분에서 이미 끝난 업무라 다시 부르지 않는다.
        row = connection.execute(text("""
            UPDATE consultation_notes SET ai_original=jsonb_set(ai_original,'{adding}','"processing"'),updated_at=now()
            WHERE id=:id AND ai_original->>'adding'='pending' RETURNING *
        """), {"id": note_id}).mappings().one_or_none()
        if row is None and store.started_design(connection, "consult_summary", note_id) == "a":
            return None  # 재전달도 감독 선점 경로만 쓴다.
        row = row or connection.execute(text("UPDATE consultation_notes SET status='processing',updated_at=now() "
                                             "WHERE id=:id AND status='pending' RETURNING *"),
                                        {"id": note_id}).mappings().one_or_none()
        if not row:
            return None
        context = audit.legacy_context(connection, row)
        return dict(row, **context) if context else dict(row, child_id=audit.legacy_child(connection, row))


def finish(note, **changes):
    """음성 경로는 올릴 때마다 새로 생겨요. 맡은 음성이 바뀌었으면 늦게 끝난 옛 작업이라 저장하지 않아요."""
    with transaction() as connection:
        connection.execute(text("""
            UPDATE consultation_notes SET status=:status,ai_original=CAST(:ai_original AS jsonb),
              drafted_at=CASE WHEN :status='draft' THEN now() END,
              content=CAST(:content AS jsonb),failure_reason=:failure_reason,updated_at=now()
            WHERE id=:id AND audio_path=:audio_path AND (status='processing' OR ai_original->>'adding'='processing')
        """), {"id": note["id"], "audio_path": note["audio_path"],
               **{k: json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS and v is not None else v for k, v in changes.items()}})


def recording_booking(conn: Connection, org_id: UUID, note_id: UUID, teacher_id: UUID, *, lock=False) -> UUID | None:
    """장애 보고의 원본이 유효한 동안만 예약 ID를 돌려준다. 결정 중인 원본은 만료 정리가 건너뛴다."""
    sql = """
        SELECT booking_id FROM consultation_notes WHERE org_id=:org AND id=:note AND created_by=:teacher
          AND (status='confirmed' OR created_at >= clock_timestamp()-:keep)
    """
    return conn.scalar(text(sql + (" FOR SHARE" if lock else "")),
                       dict(org=org_id, note=note_id, teacher=teacher_id, keep=KEEP))


def recording(conn, org_id, note_id, teacher_id):
    # shortcut: 처리 도중 프로세스가 종료되면 기존 5분 후 재업로드로 복구한다. 재선점 토큰 도입 시 자동 복구한다.
    if store.started_design(conn, "consult_summary", note_id) != "a":
        raise ValueError("A로 등록한 녹취가 아니에요")
    row = conn.execute(text("""
        SELECT id,booking_id,status,audio_path,created_at FROM consultation_notes
        WHERE org_id=:org AND id=:id AND created_by=:teacher AND status IN ('pending','draft')
          AND created_at >= clock_timestamp()-:keep FOR UPDATE
    """), dict(org=org_id, id=note_id, teacher=teacher_id,
               keep=KEEP)).mappings().one_or_none()
    if not row:
        raise ValueError("만료되었거나 처리할 수 없는 녹취예요")
    if row["status"] == "pending":
        conn.execute(text("UPDATE consultation_notes SET status='processing',updated_at=now() WHERE id=:id"),
                     dict(id=note_id))
    return dict(row)


def confirmed_summaries(conn, org_id, teacher_id, bookings):
    return conn.scalars(text("""
        SELECT content->>'summary' FROM consultation_notes WHERE org_id=:org
          AND booking_id=ANY(CAST(:ids AS uuid[])) AND confirmed_by=:teacher AND status='confirmed'
        ORDER BY confirmed_at DESC
    """), dict(org=org_id, ids=bookings, teacher=teacher_id)).all()


def save_summary(conn: Connection, org_id: UUID, booking_id: UUID, draft: dict) -> UUID:
    """서버에서 만든 초안만 반영한다. 모델을 기다리는 사이 바뀐 녹취와 만료 건은 거절한다."""
    if store.started_design(conn, "consult_summary", draft["id"]) != "a":
        raise ValueError("A로 등록한 녹취가 아니에요")
    content = ConsultationContent.model_validate(draft["content"]).model_dump(mode="json")
    original = draft["ai_original"]
    if not original["transcript"].strip() or original["content"] != content:
        raise ValueError("상담 대본과 초안을 확인해 주세요")
    saved = conn.scalar(text("""
        UPDATE consultation_notes n SET status='draft', updated_at=clock_timestamp(),
          drafted_at=clock_timestamp(),
          content=CAST(:content AS jsonb), ai_original=CAST(:original AS jsonb)
        FROM consultation_bookings b
        WHERE n.id=:id AND n.org_id=:org AND n.booking_id=:booking AND n.created_by=:teacher
          AND (b.id,b.org_id,b.teacher_id)=(n.booking_id,n.org_id,n.created_by) AND b.status='confirmed'
          AND n.status='processing' AND n.created_at >= clock_timestamp()-:keep RETURNING n.id
    """), dict(org=org_id, booking=booking_id, id=draft["id"], teacher=draft["created_by"],
               keep=KEEP, content=json.dumps(content),
               original=json.dumps(dict(original, content=content))))
    if not saved:
        raise ValueError("상담 초안을 적용할 수 없어요")
    return saved


def expire(keep):
    """올린 지 keep이 지나고 아직 확정하지 않은 상담 기록 행을 지우고, 지울 음성 파일 이름을 돌려줘요.
    나이는 조회와 같은 DB 시계로 재요."""
    with transaction() as connection:
        return [name for name in connection.scalars(text("""
            DELETE FROM consultation_notes WHERE id IN (
                SELECT id FROM consultation_notes WHERE status<>'confirmed' AND created_at < clock_timestamp()-:keep
                ORDER BY created_at LIMIT 200 FOR UPDATE SKIP LOCKED)
            RETURNING audio_path"""), {"keep": keep}) if name]
