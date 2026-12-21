"""[TEST] 알림장 작성 중 변경과 발송 뒤 상태를 실제 저장 결과로 확인한다."""

from db.seeds.pii import seed_text


from sqlalchemy import text

from app.core import users
from app.core.auth import issue_token
from app.mock import seed
from app.modules.daily_notes import stub_writer
from app.modules.daily_records.records import erase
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


def test_a_send_releases_only_current_supplies_hold(db_client, teacher, seeded_db, design_a):
    key = draft(db_client, teacher, supplies="내일 별빛축제 수건").json()["input_id"]
    regenerate(db_client, teacher, key)

    def holds():
        with seeded_db.connect() as conn:
            return conn.execute(text("""
                SELECT d.input_version,d.status,h.code,h.released_at IS NOT NULL,h.released_by
                FROM agent_dispatch d JOIN agent_holds h ON h.dispatch_id=d.id
                WHERE d.incident_id=:key ORDER BY d.input_version
            """), dict(key=key)).all()

    assert db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).status_code == 409
    previous = (1, "held", "H3", False, None)
    assert holds() == [previous, (2, "held", "H3", False, None)]
    listed = confirm_and_send(db_client, teacher)
    assert all(any(c["item_key"] == "supplies" for c in n["open_checks"]) for n in listed)
    assert holds() == [previous, (2, "done", "H3", True, seed.TEACHER)]


def add_record(engine):
    with engine.begin() as conn:
        return conn.scalar(seed_text(conn, """
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,:_pii_body,:teacher) RETURNING id
        """, writes={'_pii_body': 'daily_records.body'}, defaults={'_pii_body': '[TEST] 지울 관찰'}), dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=batch()["note_date"], teacher=seed.TEACHER))


def test_a_regeneration_rejects_stale_patch(db_client, teacher, seeded_db, design_a):
    record = add_record(seeded_db)
    key = draft(db_client, teacher, supplies="").json()["input_id"]
    before = next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))
    assert "지울 관찰" in str(before["content"])
    with seeded_db.begin() as conn:
        assert erase(conn, seed.ORG, record) == 1
    regenerate(db_client, teacher, key)
    after = next(n for n in notes(db_client, teacher) if n["id"] == before["id"])
    assert "지울 관찰" not in str(after["content"])
    stale = db_client.patch(f"{BASE}/daily-notes/{before['id']}", headers=teacher,
                            json={"content": before["content"], "version": before["version"]})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "CARD_VERSION_CONFLICT"
    assert after["version"] == before["version"] + 1


def test_a_erase_during_write_discards_stale_observation(db_client, teacher, seeded_db, design_a, monkeypatch):
    record = add_record(seeded_db)

    def write(payload):
        child = next(c for c in payload["children"] if c["child_id"] == str(seed.CHILD))
        assert "지울 관찰" in child["memo"]
        with seeded_db.begin() as conn:
            assert erase(conn, seed.ORG, record) == 1
        return stub_writer.write(payload)

    set_writer(monkeypatch, write)
    key = draft(db_client, teacher, supplies="").json()["input_id"]
    assert len(notes(db_client, teacher)) == 20
    with seeded_db.connect() as conn:
        content, original, checks = conn.execute(seed_text(conn, """
            SELECT content,ai_original,open_checks FROM daily_notes WHERE input_id=:key AND child_id=:child
        """, reads=('daily_notes.content', 'daily_notes.ai_original', 'daily_notes.open_checks')), dict(key=key, child=seed.CHILD)).one()
        assert "지울 관찰" not in str((content, original, checks))
        assert "블록 놀이" in str(content)
        assert any(c["kind"] == "draft_failed" for c in checks)


def test_a_parent_keeps_sent_note_after_move(db_client, teacher, seeded_db, design_a):
    draft(db_client, teacher, supplies="")
    listed = confirm_and_send(db_client, teacher)
    note = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    reply = db_client.post(f"{BASE}/daily-notes/{note['id']}/replies", headers=parent, json={"body": "[TEST] 이전 반 답장"})
    rid = reply.json()["request_id"]
    move_child(seeded_db)
    params = {"date": batch()["note_date"]}
    response = db_client.get(BASE + "/daily-notes", headers=parent, params=params)
    assert response.status_code == 200, response.text
    sent, = response.json()["items"]
    assert sent["id"] == note["id"] and sent["status"] == "sent"
    assert [r["request_id"] for r in sent["replies"]] == [rid]
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM child_guardians WHERE user_id=:parent AND child_id=:child"),
                     dict(parent=seed.PARENT, child=seed.CHILD))
    assert db_client.get(BASE + "/daily-notes", headers=parent, params=params).json()["items"] == []
