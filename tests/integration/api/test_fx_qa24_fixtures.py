"""[TEST] 확인·이력 시험은 문서 없는 준비물 대신 명시적인 관찰 날짜 확인을 준비해요."""
import json
from uuid import UUID

from sqlalchemy import text

from app.core.db import transaction
from app.mock import seed, store


def draft_with_check(client, teacher, *, check=None, **extra):
    from tests.integration.api.test_resources import draft, note_list
    response = draft(client, teacher, **extra)
    if response.status_code != 202:
        return response
    note = next(n for n in note_list(client, teacher).json()["items"] if n["child_id"] == str(seed.CHILD))
    checks = [*note["open_checks"], check or dict(id="c1", item_key="child", kind="date_check",
                                               problem="[TEST] 관찰 날짜 확인", sentence="[TEST] 관찰 원문")]
    if UUID(note["id"]) in store.state().notes:
        saved = store.state().notes[UUID(note["id"])]
        saved.open_checks, saved.status = checks, "needs_check"
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE daily_notes SET open_checks=CAST(:checks AS jsonb),status='needs_check' WHERE id=:id"),
                         dict(id=note["id"], checks=json.dumps(checks)))
    return response
