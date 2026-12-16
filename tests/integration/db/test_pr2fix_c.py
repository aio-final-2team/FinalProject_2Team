"""[TEST] 알림장 작성 중 변경과 발송 뒤 상태를 실제 저장 결과로 확인한다."""

from sqlalchemy import text

from app.mock import seed
from app.modules.daily_notes import stub_writer
from tests.integration.db.test_daily_notes_runner import (
    BASE, draft, set_writer, teacher as teacher,
)


def move_child(engine):
    with engine.begin() as conn:
        assert conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                            dict(room=seed.CLASS_SUN, child=seed.CHILD)).rowcount == 1


def test_legacy_move_during_write_keeps_original_roster(db_client, teacher, seeded_db, monkeypatch):
    def write(payload):
        rows = stub_writer.write(payload)
        move_child(seeded_db)
        return rows

    set_writer(monkeypatch, write)
    key = draft(db_client, teacher).json()["input_id"]
    status = db_client.get(f"{BASE}/daily-notes/drafts/{key}", headers=teacher)
    assert status.json()["draft_status"] == "succeeded"
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT count(*),bool_or(child_id=:child) FROM daily_notes WHERE input_id=:key
        """), dict(key=key, child=seed.CHILD)).one() == (20, True)
