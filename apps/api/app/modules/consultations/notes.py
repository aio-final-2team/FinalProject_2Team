"""예약 잠금으로 담임 권한·초안 변경을 지키고, 모델 호출 전 잠금을 풀어요."""

from contextlib import contextmanager
from copy import deepcopy
import json
from types import SimpleNamespace

from sqlalchemy import text

from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.modules.consultations.video import _booking

is_mock = False
JSON_FIELDS = ("ai_original", "content")


@contextmanager
def edit(user, booking_id, *, for_upload=False):
    with transaction() as connection:
        booking = _booking(connection, user, booking_id)
        row = connection.execute(text("SELECT * FROM consultation_notes WHERE booking_id=:id FOR UPDATE"),
                                 {"id": booking_id}).mappings().one_or_none()
        original = dict(row) if row else None
        box = {"note": deepcopy(original)}
        if for_upload:
            guardian = connection.execute(text("""
                    SELECT p.id,p.org_id,p.role FROM requests r
                    JOIN child_guardians g ON (g.org_id,g.child_id,g.user_id)=(r.org_id,r.child_id,r.requester_id)
                    JOIN users p ON (p.org_id,p.id)=(g.org_id,g.user_id)
                    JOIN user_consents c ON (c.org_id,c.user_id)=(p.org_id,p.id)
                    WHERE r.id=:request AND r.org_id=:org AND p.role='parent'
                      AND c.item='ai_processing' AND c.terms_version=:version
            """), {"request": booking["request_id"], "org": user.org_id, "version": CONSENT_VERSION}).mappings().one_or_none()
            box["guardian_ai_consent"] = guardian is not None
            box["guardian"] = SimpleNamespace(**guardian) if guardian is not None else None
        yield box
        if box["note"] != original:
            note = box["note"]
            fields = list(note)
            values = [f"CAST(:{f} AS jsonb)" if f in JSON_FIELDS else f":{f}" for f in fields]
            updates = ",".join(f"{f}=excluded.{f}" for f in fields if f != "booking_id")
            connection.execute(text(f"INSERT INTO consultation_notes ({','.join(fields)}) VALUES ({','.join(values)}) "
                                    f"ON CONFLICT (booking_id) DO UPDATE SET {updates}"),
                               {k: json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS and v is not None else v for k, v in note.items()})


def claim(note_id):
    with transaction() as connection:
        row = connection.execute(text("UPDATE consultation_notes SET status='processing',updated_at=now() "
                                      "WHERE id=:id AND status='pending' RETURNING *"),
                                 {"id": note_id}).mappings().one_or_none()
        return dict(row) if row else None


def finish(note_id, *, pending=False, **changes):
    with transaction() as connection:
        connection.execute(text("""
            UPDATE consultation_notes SET status=:status,ai_original=CAST(:ai_original AS jsonb),
              content=CAST(:content AS jsonb),failure_reason=:failure_reason,updated_at=now()
            WHERE id=:id AND status=:previous
        """), {"id": note_id, "previous": "pending" if pending else "processing",
               **{k: json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS and v is not None else v for k, v in changes.items()}})


def expire(before):
    """before보다 먼저 올리고 아직 확정하지 않은 상담 기록 행을 지우고, 지울 음성 파일 이름을 돌려줘요."""
    with transaction() as connection:
        return [name for name in connection.scalars(text("""
            DELETE FROM consultation_notes WHERE id IN (
                SELECT id FROM consultation_notes WHERE status<>'confirmed' AND created_at < :before
                ORDER BY created_at LIMIT 200 FOR UPDATE SKIP LOCKED)
            RETURNING audio_path"""), {"before": before}) if name]
