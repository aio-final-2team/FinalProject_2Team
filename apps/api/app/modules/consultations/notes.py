"""예약 잠금으로 담임 권한·초안 변경을 지키고, 모델 호출 전 잠금을 풀어요."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import json
from uuid import UUID

from app.core.pii_fields import codec_row, pii_json
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.db import transaction
from app.api.schemas.consultation_notes import ConsultationContent
from app.core import config
from app.core.constants import CONSULTATION_DRAFT_KEEP_DAYS
from app.modules.consultations import audit
from app.modules.consultations.video import _booking
from app.modules.orchestration import store

is_mock = False
JSON_FIELDS = ("ai_original", "content")
KEEP = timedelta(days=CONSULTATION_DRAFT_KEEP_DAYS)


@contextmanager
def edit(user, booking_id):
    with transaction() as connection:
        booking = _booking(connection, user, booking_id)
        row = connection.execute(pii_json("SELECT * FROM consultation_notes WHERE booking_id=:id FOR UPDATE", reads=('consultation_notes.failure_reason', 'consultation_notes.ai_original', 'consultation_notes.content')),
                                 {"id": booking_id}).mappings().one_or_none()
        original = dict(row) if row else None
        box = {"note": deepcopy(original)}
        yield box
        if box["note"] != original:
            note = box["note"]
            fields = list(note)
            values = [f"CAST(:{f} AS jsonb)" if f in JSON_FIELDS else f":{f}" for f in fields]
            updates = ",".join(f"{f}=excluded.{f}" for f in fields if f != "booking_id")
            connection.execute(text(f"INSERT INTO consultation_notes ({','.join(fields)}) VALUES ({','.join(values)}) "
                                    f"ON CONFLICT (booking_id) DO UPDATE SET {updates}"),
                               {k: json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS and v is not None else v for k, v in codec_row(note, "consultation_notes").items()})
            audit.note_changed(connection, user, booking, original, note)

            if config.settings.agent_design == "a" and note["status"] == "pending" and (
                    not original or original["id"] != note["id"]):
                from .preparation import enqueue
                enqueue(connection, user.org_id, booking_id, note_id=note["id"])


def claim(note_id):
    with transaction() as connection:
        if store.started_design(connection, "consult_summary", note_id) == "a":
            return None  # 재전달도 감독 선점 경로만 쓴다.
        row = connection.execute(pii_json("UPDATE consultation_notes SET status='processing',updated_at=now() "
                                      "WHERE id=:id AND status='pending' RETURNING *", reads=('consultation_notes.failure_reason', 'consultation_notes.ai_original', 'consultation_notes.content')),
                                 {"id": note_id}).mappings().one_or_none()
        if row:
            # 권한 회복 뒤 재처리할 수 있게 실패하면 pending으로 롤백해요.
            authorize(connection, dict(row))
        return dict(row, child_id=audit.legacy_child(connection, row)) if row else None


def finish(note_id, *, pending=False, **changes):
    with transaction() as connection:
        if pending and store.started_design(connection, "consult_summary", note_id) == "a":
            return
        connection.execute(pii_json("""
            UPDATE consultation_notes SET status=:status,ai_original=CAST(:ai_original AS jsonb),
              drafted_at=CASE WHEN :status='draft' THEN now() END,
              content=CAST(:content AS jsonb),failure_reason=:failure_reason,updated_at=now()
            WHERE id=:id AND status=:previous
        """, writes={'failure_reason': 'consultation_notes.failure_reason', "ai_original": 'consultation_notes.ai_original', "content": 'consultation_notes.content'}), {"id": note_id, "previous": "pending" if pending else "processing",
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
        SELECT id,org_id,created_by,booking_id,status,audio_path,created_at FROM consultation_notes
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
    return [(content or {}).get("summary") for content in conn.scalars(pii_json("""
        SELECT content FROM consultation_notes WHERE org_id=:org
          AND booking_id=ANY(CAST(:ids AS uuid[])) AND confirmed_by=:teacher AND status='confirmed'
        ORDER BY confirmed_at DESC
    """, reads=('consultation_notes.content',)), dict(org=org_id, ids=bookings, teacher=teacher_id)).all()]


def save_summary(conn: Connection, org_id: UUID, booking_id: UUID, draft: dict) -> UUID:
    """서버에서 만든 초안만 반영한다. 모델을 기다리는 사이 바뀐 녹취와 만료 건은 거절한다."""
    if store.started_design(conn, "consult_summary", draft["id"]) != "a":
        raise ValueError("A로 등록한 녹취가 아니에요")
    content = ConsultationContent.model_validate(draft["content"]).model_dump(mode="json")
    original = draft["ai_original"]
    if not original["transcript"].strip() or original["content"] != content:
        raise ValueError("상담 대본과 초안을 확인해 주세요")
    saved = conn.scalar(pii_json("""
        UPDATE consultation_notes n SET status='draft', updated_at=clock_timestamp(),
          drafted_at=clock_timestamp(),
          content=CAST(:content AS jsonb), ai_original=CAST(:original AS jsonb)
        FROM consultation_bookings b
        WHERE n.id=:id AND n.org_id=:org AND n.booking_id=:booking AND n.created_by=:teacher
          AND (b.id,b.org_id,b.teacher_id)=(n.booking_id,n.org_id,n.created_by) AND b.status='confirmed'
          AND n.status='processing' AND n.created_at >= clock_timestamp()-:keep RETURNING n.id
    """, writes={"content": 'consultation_notes.content', 'original': 'consultation_notes.ai_original'}), dict(org=org_id, booking=booking_id, id=draft["id"], teacher=draft["created_by"],
               keep=KEEP, content=json.dumps(content),
               original=json.dumps(dict(transcript=original["transcript"], content=content))))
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


def authorize(connection, note):
    from app.core import users
    from app.modules.consents.consents import _get
    from app.modules.consultations.preparation import _scope
    from app.modules.consents.consents import classroom
    target = _scope(connection, note["org_id"], note["booking_id"])
    if target.teacher_id != note["created_by"]:
        raise PermissionError("예약 담임이 바뀌었어요")
    user = users.get_member(target.teacher_id, connection=connection)
    if not user or not user.is_active or user.org_id != note["org_id"]:
        raise PermissionError("예약 담임 권한이 만료됐어요")
    if not _get(connection, user)["complete"]:
        from app.core.errors import ApiError
        raise ApiError(403, "CONSENT_REQUIRED")
    child = connection.execute(text("SELECT * FROM children WHERE id=:id"), {"id": target.child_id}).mappings().one()
    if child["withdrawn_at"] or not any(row["child_id"] == target.child_id and row["complete"]
            for row in classroom(user, target.classroom_id, connection=connection)["items"]):
        raise PermissionError("상담 대상의 현재 동의가 필요해요")

