"""[TEST] 보호자별 발송 결과와 교사의 알림장 재발송을 실제 큐와 대조해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json, event_query

from app.core import config, users
from app.core.auth import issue_token
from app.core.schedule import KST
from app.mock import seed
from app.modules.notifications import delivery, notifications
from tests.integration.db.test_daily_notes_runner import BASE, draft, teacher as teacher
from tests.integration.db.test_pr2fix_c import confirm_and_send

PRIVATE = "[TEST] 건강 상담과 알림장 원문"


def headers(key):
    return {"Authorization": "Bearer " + issue_token(users.get_user(key))}


def history(engine):
    with engine.connect() as conn:
        rows = conn.execute(event_query("""
            SELECT daily_note_id,actor_id,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
            WHERE detail->>'tool'='guardian_delivery' ORDER BY id
        """)).all()
        assert PRIVATE not in str(rows)
        return rows


def notices(engine):
    with engine.connect() as conn:
        return {r["id"]: dict(r) for r in conn.execute(pii_json("""
            SELECT * FROM notifications WHERE kind IN ('note_sent','note_corrected')
        """, reads=('notifications.title', 'notifications.body'))).mappings()}


@pytest.mark.parametrize(("design", "level"), [("legacy", "basic"), ("a", "debug")])
def test_guardian_reply_and_booking(seeded_db, monkeypatch, design, level):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design, log_detail=level))
    now = datetime.now(KST) + timedelta(minutes=1)
    with seeded_db.begin() as conn:
        req = dict(conn.execute(pii_json('SELECT * FROM requests WHERE id=:id', reads=('requests.title', 'requests.body', 'requests.care_detail')),
                                dict(id=seed.REQUEST_COUGH)).mappings().one())
        for kind, recipient in (("sent_or_booked", seed.PARENT), ("consultation_booked", seed.PARENT_OTHER),
                                ("consultation_delayed", seed.PARENT),
                                ("new_card", seed.TEACHER)):
            event = dict(id=uuid4(), card_id=None, created_at=now)
            notifications.enqueue(conn, event, req, recipient, kind, PRIVATE)
        conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.PARENT_OTHER))
    delivery.deliver_pending(now)
    result = {d["kind"]: d for _, _, d in history(seeded_db)}
    assert set(result) == {"sent_or_booked", "consultation_booked", "consultation_delayed"}
    expired = result["consultation_delayed"]
    assert (expired["outcome"], expired["attempts"], expired["code"]) == ("held", 0, "CONSULTATION_ENDED")
    sent, failed = result["sent_or_booked"], result["consultation_booked"]
    assert sent["recipient_id"] == str(seed.PARENT) and sent["request_id"] == str(seed.REQUEST_COUGH)
    assert (sent["outcome"], sent["attempts"], sent["retries"], sent["code"]) == ("sent", 1, 0, None)
    assert failed["recipient_id"] == str(seed.PARENT_OTHER)
    assert (failed["outcome"], failed["attempts"], failed["code"]) == ("failed", 0, "RECIPIENT_UNAVAILABLE")


@pytest.fixture
def sent_batch(db_client, teacher, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    key = draft(db_client, teacher, activities=PRIVATE, supplies="").json()["input_id"]
    listed = confirm_and_send(db_client, teacher)
    return f"{BASE}/daily-notes/drafts/{key}/delivery", listed


def test_one_failure_button_then_one_success(db_client, seeded_db, teacher, sent_batch, monkeypatch):
    path, _ = sent_batch
    before = notices(seeded_db)
    assert len(before) == sum(len(c["guardian_ids"]) for c in seed.CHILDREN if c["classroom_id"] == seed.CLASS_STAR)
    failed, = [n for n in before.values() if n["recipient_id"] == seed.PARENT]
    ok, = [n for n in before.values() if n["recipient_id"] == seed.PARENT_OTHER]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE notifications SET read_at=now() WHERE id=:id"), dict(id=failed["id"]))
    real = delivery._deliver

    def fail_one(conn, row, now):
        real(conn, row, now)
        if row["id"] == failed["id"]:
            raise RuntimeError(PRIVATE)

    now = datetime.now(KST) + timedelta(minutes=1)
    with monkeypatch.context() as patch:
        patch.setattr(delivery, "_deliver", fail_one)
        delivery.deliver_pending(now)
        result = db_client.get(path, headers=teacher)
        assert result.status_code == 200, result.text
        assert result.json()["failed_count"] == 0 and result.json()["pending_count"] == 1
        assert db_client.post(path + "/retry", headers=teacher).json()["requeued_count"] == 0
        delivery.deliver_pending(now + timedelta(minutes=1))
        delivery.deliver_pending(now + timedelta(minutes=3))
    delivery.deliver_pending(now + timedelta(days=1))
    previous = notices(seeded_db)
    assert previous[failed["id"]]["status"] == "failed"
    data = history(seeded_db)
    failures = [d for note, _, d in data if note == failed["subject_id"]]
    assert [(d["outcome"], d["retries"]) for d in failures] == [("failed", i) for i in range(3)]
    assert all(d["code"] and d["target_id"] == failed["id"] for d in failures)
    assert [d["outcome"] for note, _, d in data if note == ok["subject_id"]] == ["sent"]
    assert db_client.get(path, headers=teacher).json() == dict(failed_count=1, pending_count=0, retryable_count=1)
    for key, status in ((seed.PARENT, 403), (seed.DIRECTOR, 403), (seed.TEACHER_OTHER, 404)):
        actor = headers(key)
        assert db_client.get(path, headers=actor).status_code == status
        assert db_client.post(path + "/retry", headers=actor).status_code == status
    assert notices(seeded_db) == previous

    def retry(_):
        response = db_client.post(path + "/retry", headers={**teacher, "X-Request-ID": "[TEST] private memo"})
        return response.json()["requeued_count"]

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(retry, range(2))) == [0, 1]
    assert db_client.get(path, headers=teacher).json()["pending_count"] == 1
    assert delivery.deliver_pending(now + timedelta(minutes=5)) == 1
    assert retry(None) == 0
    after = notices(seeded_db)
    assert after.keys() == before.keys()
    assert all(after[key] == row for key, row in previous.items() if key != failed["id"])
    row = after[failed["id"]]
    assert row["status"] == "sent" and row["dedupe_key"] == failed["dedupe_key"]
    assert row["last_error"] is None and row["read_at"] == previous[row["id"]]["read_at"] is not None
    assert db_client.get(path, headers=teacher).json()["failed_count"] == 0
    manual, success = history(seeded_db)[-2:]
    assert manual.actor_id == seed.TEACHER and manual.detail["outcome"] == "requeued"
    assert manual.detail["trace_id"] and "private memo" not in str(manual.detail)
    assert success.detail["outcome"] == "sent" and success.detail["retries"] == 3
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT from_status,to_status FROM events WHERE daily_note_id=:id
            AND detail->>'tool'='guardian_delivery' ORDER BY id
        """), dict(id=failed["subject_id"])).all() == [
            ("pending", "pending"), ("pending", "pending"), ("pending", "failed"),
            ("failed", "pending"), ("pending", "sent")]


def test_latest_correction_only_and_current_guardian(db_client, teacher, sent_batch, seeded_db):
    from tests.integration.api.test_daily_notes import correction_body

    path, listed = sent_batch
    note = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    for _ in range(2):
        note = db_client.post(f"{BASE}/daily-notes/{note['id']}/correct", headers=teacher,
                              json=correction_body(note)).json()["note"]
    with seeded_db.begin() as conn:
        conn.execute(text("""
            UPDATE notifications SET status='failed', attempts=3 WHERE subject_id=:id
        """), dict(id=note["id"]))
        conn.execute(text("DELETE FROM child_guardians WHERE child_id=:id"), dict(id=seed.CHILD))
    assert db_client.post(path + "/retry", headers=teacher).json()["requeued_count"] == 0
    with seeded_db.begin() as conn:
        conn.execute(text("""
            INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:user,'other')
        """), dict(org=seed.ORG, child=seed.CHILD, user=seed.PARENT))
        conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.PARENT))
    status = db_client.get(path, headers=teacher).json()
    assert status["failed_count"] == 1 and status["retryable_count"] == 0
    assert db_client.post(path + "/retry", headers=teacher).json()["requeued_count"] == 0
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE users SET is_active=true WHERE id=:id"), dict(id=seed.PARENT))
        conn.execute(text("UPDATE children SET withdrawn_at=now() WHERE id=:id"), dict(id=seed.CHILD))
    assert db_client.post(path + "/retry", headers=teacher).json()["requeued_count"] == 0
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET withdrawn_at=NULL WHERE id=:id"), dict(id=seed.CHILD))
    assert db_client.get(path, headers=teacher).json()["failed_count"] == 1
    assert db_client.post(path + "/retry", headers=teacher).json()["requeued_count"] == 1
    rows = [r for r in notices(seeded_db).values() if str(r["subject_id"]) == note["id"]]
    assert len(rows) == 3
    current, = [r for r in rows if r["status"] == "pending"]
    assert current["dedupe_key"] == f"daily_note_corrected:{note['id']}:{note['version']}:{seed.PARENT}"
    assert len(history(seeded_db)) == 1


def test_legacy_batch_stays_read_only_after_switch(db_client, seeded_db, teacher, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    key = draft(db_client, teacher, activities=PRIVATE).json()["input_id"]
    confirm_and_send(db_client, teacher)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.PARENT))
    delivery.deliver_pending(datetime.now(KST) + timedelta(minutes=1))
    result = history(seeded_db)
    assert {d["outcome"] for _, _, d in result if d["kind"] == "note_sent"} == {"failed", "sent"}
    before = notices(seeded_db)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    path = f"{BASE}/daily-notes/drafts/{key}/delivery"
    assert db_client.post(path + "/retry", headers=teacher).status_code == 404
    assert notices(seeded_db) == before


def test_siblings_count_once_and_retry_only_failed_notes(db_client, teacher, seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    with seeded_db.begin() as conn:
        # 같은 반의 두 아이를 돌보는 보호자와 둘째 아이의 다른 보호자.
        second = conn.scalar(text("""
            SELECT c.id FROM children c JOIN child_guardians g ON (g.org_id,g.child_id)=(c.org_id,c.id)
            WHERE c.classroom_id=:room AND g.user_id=:parent
        """), dict(room=seed.CLASS_STAR, parent=seed.PARENT_OTHER))
        conn.execute(text("""
            INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:user,'other')
        """), dict(org=seed.ORG, child=second, user=seed.PARENT))
    key = draft(db_client, teacher, activities=PRIVATE, supplies="").json()["input_id"]
    confirm_and_send(db_client, teacher)
    path = f"{BASE}/daily-notes/drafts/{key}/delivery"
    with seeded_db.begin() as conn:
        assert conn.execute(text("""
            UPDATE notifications SET status='failed',attempts=3 WHERE recipient_id=:parent AND kind='note_sent'
        """), dict(parent=seed.PARENT)).rowcount == 2
    now = datetime.now(KST) + timedelta(minutes=1)
    delivery.deliver_pending(now)
    before = notices(seeded_db)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert db_client.get(path, headers=teacher).json() == dict(failed_count=1, pending_count=0, retryable_count=1)
    assert db_client.post(path + "/retry", headers=teacher).json() == {"requeued_count": 1}
    assert delivery.deliver_pending(now) == 2
    after = notices(seeded_db)
    assert all(after[k] == n for k, n in before.items() if n["recipient_id"] != seed.PARENT)
    assert [d["outcome"] for _, _, d in history(seeded_db) if d["recipient_id"] == str(seed.PARENT)] == [
        "requeued", "requeued", "sent", "sent"]


def test_audit_db_failure_does_not_mark_delivery_failed(seeded_db, monkeypatch, caplog):
    from app.modules.notifications import guardian_delivery
    from tests.integration.db.test_notification_delivery import NOW, insert, notice

    def reject(conn, *args):
        conn.execute(text("SELECT 1/0"))

    target = insert(seeded_db, key=PRIVATE)
    monkeypatch.setattr(guardian_delivery, "_write", reject)
    assert delivery.deliver_pending(NOW) == 1
    assert notice(seeded_db, target)["status"] == "sent"
    assert "기록 실패" in caplog.text and PRIVATE not in caplog.text
    assert history(seeded_db) == []
