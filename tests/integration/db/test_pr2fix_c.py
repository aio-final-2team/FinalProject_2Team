"""[TEST] 알림장 작성 중 변경과 발송 뒤 상태를 실제 저장 결과로 확인한다."""

from sqlalchemy import text

from app.mock import seed
from app.modules.daily_notes import stub_writer
from tests.integration.db.test_daily_notes_runner import (
    BASE, batch, design_a as design_a, draft, notes, set_writer, teacher as teacher,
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


def confirm_and_send(client, teacher):
    listed = notes(client, teacher)
    assert len(listed) == 20
    for note in listed:
        response = client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
            "confirm": True, "resolved_checks": [c["id"] for c in note["open_checks"]]})
        assert response.status_code == 200, response.text
    assert client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).json()["sent_count"] == 20
    return listed


def test_legacy_send_uses_one_timestamp(db_client, teacher, seeded_db):
    key = draft(db_client, teacher).json()["input_id"]
    confirm_and_send(db_client, teacher)
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT count(*),bool_and(c.closed_at=n.sent_at AND c.updated_at=n.sent_at)
            FROM cards c JOIN daily_notes n ON c.subject_id=n.input_id
            WHERE n.input_id=:key AND c.status='done' AND n.status='sent'
        """), dict(key=key)).one() == (20, True)


def regenerate(client, teacher, key):
    response = client.post(f"{BASE}/daily-notes/drafts/{key}/regenerate", headers=teacher)
    assert response.status_code == 202, response.text


def test_a_send_closes_all_batch_reviews(db_client, teacher, seeded_db, design_a):
    key = draft(db_client, teacher, supplies="").json()["input_id"]
    regenerate(db_client, teacher, key)
    confirm_and_send(db_client, teacher)
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT c.status,r.status,count(*) FROM agent_reviews r JOIN cards c ON c.id=r.card_id
            WHERE c.subject_id=:key AND r.kind='daily_note' GROUP BY c.status,r.status
        """), dict(key=key)).all() == [("done", "done", 40)]
