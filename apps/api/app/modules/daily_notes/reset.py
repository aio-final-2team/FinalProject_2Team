"""QA 알림장 초기화. 입력 잠금부터 감사 기록까지 한 트랜잭션이에요."""

from app.core.pii_fields import event_write
import json

from sqlalchemy import text

from app.core.db import transaction
from app.core.scope import classroom_in_scope


def reset(user, classroom_id, note_date):
    with transaction() as connection:
        classroom_in_scope(user, classroom_id, connection=connection)
        values = {"org": user.org_id, "class": classroom_id, "date": note_date}
        inputs = connection.scalars(text("""
            SELECT id FROM daily_note_inputs
            WHERE org_id=:org AND classroom_id=:class AND note_date=:date FOR UPDATE
        """), values).all()
        values["inputs"] = inputs
        values["notes"] = connection.scalars(text("""
            SELECT id FROM daily_notes WHERE org_id=:org AND input_id=ANY(CAST(:inputs AS uuid[]))
        """), values).all()
        values["cards"] = connection.scalars(text("""
            SELECT id FROM cards WHERE org_id=:org AND subject_type='daily_note_batch'
            AND subject_id=ANY(CAST(:inputs AS uuid[]))
        """), values).all()
        unlinked = connection.execute(text("""
            UPDATE requests SET source_note_id=NULL
            WHERE org_id=:org AND source_note_id=ANY(CAST(:notes AS uuid[]))
        """), values).rowcount
        deleted = {"inputs": len(inputs), "notes": len(values["notes"]), "cards": len(values["cards"])}
        for table, condition in (
            ("notifications", "card_id=ANY(CAST(:cards AS uuid[])) OR "
             "(subject_type='daily_note' AND subject_id=ANY(CAST(:notes AS uuid[])))"),
            ("events", "card_id=ANY(CAST(:cards AS uuid[])) OR daily_note_id=ANY(CAST(:notes AS uuid[]))"),
            ("approvals", "card_id=ANY(CAST(:cards AS uuid[]))"),
        ):
            count = connection.execute(text(f"DELETE FROM {table} WHERE org_id=:org AND ({condition})"), values).rowcount
            if table in ("notifications", "events"):
                deleted[table] = count
        # 승인 답(saved_answers)은 문의 답변 카드에서만 생겨 알림장 묶음 카드를 가리키지 않아요.
        connection.execute(text("""
            UPDATE memories SET source_card_id=NULL WHERE org_id=:org AND source_card_id=ANY(CAST(:cards AS uuid[]))
        """), values)
        for table, ids in (("cards", "cards"), ("daily_notes", "notes"), ("daily_note_inputs", "inputs")):
            connection.execute(text(f"DELETE FROM {table} WHERE org_id=:org AND id=ANY(CAST(:{ids} AS uuid[]))"), values)
        detail = {"tool": "qa_daily_note_reset", "classroom_id": str(classroom_id),
                  "note_date": note_date.isoformat(), "deleted": deleted}
        event_write(connection, """
            INSERT INTO events(org_id,actor_type,actor_id,action,detail,secure_detail)
            VALUES (:org,'user',:actor,'tool_called',CAST(:detail AS jsonb),:secure_detail)
        """, {"org": user.org_id, "actor": user.id, "detail": json.dumps(detail)})
    return {"classroom_id": classroom_id, "note_date": note_date,
            "deleted": deleted, "unlinked_replies": unlinked}
