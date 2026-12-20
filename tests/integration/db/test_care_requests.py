"""T46 동시 완료·감사 실패 롤백과 0008 되돌리기를 실제 임시 DB에서 검사해요."""

from db.seeds.pii import seed_text


from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

from alembic import command
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

from app.core import config
from app.main import app
from app.mock import seed
from app.modules.requests import events

pytestmark = pytest.mark.usefixtures('pii_migration_vectors')


BASE = "/api/v1"


def setup_request(client):
    def login(who):
        result = client.post(BASE + "/auth/login", json={"login_id": who, "password": "demo1234"})
        assert result.status_code == 200, result.text
        return {"Authorization": "Bearer " + result.json()["access_token"]}
    parent, teacher = login("parent01"), login("teacher01")
    result = client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": "care-db-test-0001", "child_id": str(seed.CHILD),
        "type": "medication", "body": "[TEST] 보호자 원문 그대로"})
    assert result.status_code == 202, result.text
    rid = result.json()["request"]["id"]
    assert client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                       json={"decision": "confirm", "version": 1}).status_code == 200
    return rid, teacher


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_overlapping_completions_wait_and_create_one_event_and_notification(db_client, seeded_db, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    rid, teacher = setup_request(db_client)
    entered, release, second_started = Event(), Event(), Event()
    original = events.record
    def pause_record(connection, req, action, **kw):
        if action == "completed":
            entered.set()
            assert release.wait(5)
        return original(connection, req, action, **kw)
    monkeypatch.setattr(events, "record", pause_record)
    def complete(second=False):
        with TestClient(app) as client:
            if second:
                second_started.set()
            return client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                               json={"decision": "complete", "version": 1})
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(complete)
        assert entered.wait(5)
        second = pool.submit(complete, True)
        try:
            assert second_started.wait(5)
            with pytest.raises(TimeoutError):
                second.result(timeout=0.25)
        finally:
            release.set()
        left, right = first.result(timeout=5), second.result(timeout=5)
    assert left.status_code == right.status_code == 200
    assert left.json() == right.json()
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='completed'"),
                                 {"id": rid}) == 1
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id AND kind='completed'"),
                                 {"id": rid}) == 1


def test_audit_failure_rolls_back_completion_and_notification(db_client, seeded_db, monkeypatch):
    rid, teacher = setup_request(db_client)
    original = events.notify_event
    def fail_after_notification(connection, event, req, card):
        original(connection, event, req, card)
        if event["action"] == "completed":
            raise RuntimeError("[TEST] 완료 이력 처리 실패")
    monkeypatch.setattr(events, "notify_event", fail_after_notification)
    result = db_client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                            json={"decision": "complete", "version": 1})
    assert result.status_code == 500 and result.json()["error"]["code"] == "INTERNAL_ERROR"
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": rid}) == "assigned"
        assert connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='completed'"),
                                 {"id": rid}) == 0
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id AND kind='completed'"),
                                 {"id": rid}) == 0


def test_0008_round_trip_preserves_request_and_check_records(db_client, seeded_db, alembic_config):
    rid, _ = setup_request(db_client)
    command.downgrade(alembic_config, "0007")
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": rid}) == "assigned"
        assert connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id"), {"id": rid}) == 2
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id"), {"id": rid}) == 0
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == ScriptDirectory.from_config(alembic_config).get_current_head()
        assert connection.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": rid}) == "assigned"


def test_correction_holds_request_lock_and_stale_confirmation_waits_then_conflicts(db_client, seeded_db, monkeypatch):
    from app.modules.requests import requests

    rid, teacher = setup_request(db_client)
    login = db_client.post(BASE + "/auth/login", json={"login_id": "parent01", "password": "demo1234"})
    parent = {"Authorization": "Bearer " + login.json()["access_token"]}
    entered, release, second_started = Event(), Event(), Event()
    original = requests.set_status
    def pause_correction(connection, req, to_status, **kw):
        if kw.get("care_message"):
            entered.set()
            assert release.wait(5)
        return original(connection, req, to_status, **kw)
    monkeypatch.setattr(requests, "set_status", pause_correction)
    def send(cancel):
        with TestClient(app) as client:
            if cancel:
                return client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 취소"})
            second_started.set()
            return client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                               json={"decision": "confirm", "version": 1})
    with ThreadPoolExecutor(max_workers=2) as pool:
        cancellation = pool.submit(send, True)
        assert entered.wait(5)
        confirmation = pool.submit(send, False)
        try:
            assert second_started.wait(5)
            with pytest.raises(TimeoutError):
                confirmation.result(timeout=0.5)
        finally:
            release.set()
        assert cancellation.result(timeout=5).status_code == 201
        result = confirmation.result(timeout=5)
    assert result.status_code == 409 and result.json()["error"]["code"] == "CARD_VERSION_CONFLICT"
    detail = db_client.get(f"{BASE}/requests/{rid}", headers=teacher).json()
    assert detail["care"]["version"] == 2 and detail["care"]["confirmed_at"] is None


def test_detail_keeps_messages_and_version_consistent_while_correction_arrives(db_client, seeded_db, monkeypatch):
    from app.modules.requests import care

    rid, teacher = setup_request(db_client)
    login = db_client.post(BASE + "/auth/login", json={"login_id": "parent01", "password": "demo1234"})
    parent = {"Authorization": "Bearer " + login.json()["access_token"]}
    entered, release, second_started = Event(), Event(), Event()
    original = care.view
    def pause_view(connection, req):
        if not entered.is_set():
            entered.set()
            assert release.wait(5)
        return original(connection, req)
    monkeypatch.setattr(care, "view", pause_view)
    def send(correction):
        with TestClient(app) as client:
            if correction:
                second_started.set()
                return client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 정정"})
            return client.get(f"{BASE}/requests/{rid}", headers=teacher)
    with ThreadPoolExecutor(max_workers=2) as pool:
        detail = pool.submit(send, False)
        assert entered.wait(5)
        correction = pool.submit(send, True)
        try:
            assert second_started.wait(5)
            with pytest.raises(TimeoutError):
                correction.result(timeout=0.5)
        finally:
            release.set()
        seen = detail.result(timeout=5)
        assert correction.result(timeout=5).status_code == 201
    assert seen.status_code == 200, seen.text
    assert seen.json()["care"]["version"] == 1 and len(seen.json()["messages"]) == 1
    latest = db_client.get(f"{BASE}/requests/{rid}", headers=teacher).json()
    assert latest["care"]["version"] == 2 and len(latest["messages"]) == 2


def test_pickup_notification_delivers_and_retries_after_hours_without_workday_delay(db_client, seeded_db, monkeypatch):
    from datetime import datetime, timedelta
    from app.core.schedule import KST
    from app.modules.notifications import delivery

    evening = datetime(2026, 11, 20, 19, 30, tzinfo=KST)
    with seeded_db.begin() as connection:
        connection.execute(text("DELETE FROM notifications"))
        connection.execute(seed_text(connection, """
            INSERT INTO notifications(org_id,recipient_id,request_id,kind,title,dedupe_key,deliver_after,next_attempt_at)
            VALUES (:org,:teacher,:request,'care_requested',:_pii_title,'test:pickup-evening',:now,:now)
        """, writes={'_pii_title': 'notifications.title'}, defaults={'_pii_title': '[TEST] 귀가 변경'}), {"org": seed.ORG, "teacher": seed.TEACHER, "request": seed.REQUEST_PICKUP, "now": evening})
    original = delivery._deliver
    def fail_once(*args):
        raise RuntimeError("[TEST] 앱 안 발송 실패")
    monkeypatch.setattr(delivery, "_deliver", fail_once)
    assert delivery.deliver_pending(evening) == 0
    with seeded_db.connect() as connection:
        retry = connection.execute(seed_text(connection, "SELECT * FROM notifications WHERE dedupe_key='test:pickup-evening'", reads=('notifications.title', 'notifications.body'))).mappings().one()
    assert retry["next_attempt_at"] == evening + timedelta(seconds=60)
    assert retry["attempts"] == 1
    monkeypatch.setattr(delivery, "_deliver", original)
    assert delivery.deliver_pending(evening + timedelta(seconds=60)) == 1
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT status FROM notifications WHERE dedupe_key='test:pickup-evening'")) == "sent"


def test_note_listing_uses_one_connection_and_one_bulk_request_query(db_client, seeded_db, monkeypatch):
    from contextlib import contextmanager
    from sqlalchemy import event
    from app.modules.daily_notes import notes
    from app.core.schedule import KST
    from datetime import datetime

    _, teacher = setup_request(db_client)
    day = datetime.now(KST).date().isoformat()
    result = db_client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR), "note_date": day, "activities": "[TEST] 놀이", "supplies": "수건"})
    assert result.status_code == 202, result.text
    opens, queries = [], []
    original = notes.transaction
    @contextmanager
    def counted_connection():
        opens.append(True)
        with original() as connection:
            yield connection
    def count_query(connection, cursor, statement, parameters, context, many):
        if "SELECT id,type,status,child_id" in statement and "FROM requests" in statement:
            queries.append(statement)
    monkeypatch.setattr(notes, "transaction", counted_connection)
    event.listen(seeded_db, "before_cursor_execute", count_query)
    try:
        listed = db_client.get(BASE + "/daily-notes", headers=teacher,
                               params={"date": day, "classroom_id": str(seed.CLASS_STAR), "size": 100})
    finally:
        event.remove(seeded_db, "before_cursor_execute", count_query)
    assert listed.status_code == 200, listed.text
    assert len(listed.json()["items"]) == 20
    assert len(opens) == len(queries) == 1


@pytest.mark.parametrize("action", ["care_updated", "cancelled", "dismissed"])
def test_care_mutations_roll_back_values_events_and_notifications_together(db_client, seeded_db, monkeypatch, action):
    rid, teacher = setup_request(db_client)
    login = db_client.post(BASE + "/auth/login", json={"login_id": "parent01", "password": "demo1234"})
    parent = {"Authorization": "Bearer " + login.json()["access_token"]}
    before = db_client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    with seeded_db.connect() as connection:
        count = connection.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id"), {"id": rid})
        audit = connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id"), {"id": rid})
    original = events.notify_event
    def fail(connection, event, req, card):
        original(connection, event, req, card)
        if event["action"] == action:
            raise RuntimeError("[TEST] 돌봄 이력 뒤 실패")
    monkeypatch.setattr(events, "notify_event", fail)
    if action == "care_updated":
        result = db_client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                                 json={"version": 1, "medication_name": "[TEST] 바꾸면 안 되는 값"})
    elif action == "cancelled":
        result = db_client.post(f"{BASE}/requests/{rid}/cancel", headers=parent)
    else:
        result = db_client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                                json={"version": 1, "decision": "reject", "reason_text": "[TEST] 사유"})
    assert result.status_code == 500, result.text
    assert db_client.get(f"{BASE}/requests/{rid}", headers=parent).json() == before
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id"), {"id": rid}) == count
        assert connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id"), {"id": rid}) == audit
        assert connection.scalar(seed_text(connection, 'SELECT care_detail FROM requests WHERE id=:id', reads=('requests.care_detail',)), {"id": rid}).get("medication_name") is None


@pytest.mark.parametrize("first_action", ["care_updated", "cancelled", "completed"])
def test_care_mutations_serialize_with_completion(db_client, seeded_db, monkeypatch, first_action):
    from app.modules.requests import care

    rid, teacher = setup_request(db_client)
    login = db_client.post(BASE + "/auth/login", json={"login_id": "parent01", "password": "demo1234"})
    parent = {"Authorization": "Bearer " + login.json()["access_token"]}
    entered, release, second_started = Event(), Event(), Event()
    original = care.set_status
    def pause(connection, req, status, **kwargs):
        if kwargs["action"] == first_action:
            entered.set()
            assert release.wait(5)
        return original(connection, req, status, **kwargs)
    monkeypatch.setattr(care, "set_status", pause)
    def send(first):
        with TestClient(app) as client:
            if not first:
                second_started.set()
            if first and first_action == "care_updated":
                return client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                                    json={"version": 1, "medication_dose": "[TEST] 1mL"})
            if (first and first_action == "cancelled") or (not first and first_action == "completed"):
                return client.post(f"{BASE}/requests/{rid}/cancel", headers=parent)
            return client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                               json={"version": 1, "decision": "complete"})
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(send, True)
        assert entered.wait(5)
        second = pool.submit(send, False)
        try:
            assert second_started.wait(5)
            with pytest.raises(TimeoutError):
                second.result(timeout=0.25)
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200
        rejected = second.result(timeout=5)
    expected = "CARD_VERSION_CONFLICT" if first_action == "care_updated" else "INVALID_TRANSITION"
    assert rejected.status_code == 409 and rejected.json()["error"]["code"] == expected
    detail = db_client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert detail["request"]["status"] == {"care_updated": "received", "cancelled": "rejected", "completed": "completed"}[first_action]
    if first_action == "care_updated":
        assert detail["care"]["version"] == 2 and detail["care"]["confirmed_at"] is None
        assert detail["care"]["medication_dose"] == "[TEST] 1mL"


def test_note_ports_limit_private_evidence_and_replay_record_erasure(seeded_db):
    from datetime import timedelta
    from app.modules.daily_notes import ports
    from app.modules.daily_records import records
    from app.modules.orchestration.interfaces import Scope

    with seeded_db.begin() as conn:
        now = conn.scalar(text("SELECT now()"))
        day = now.date()
        target = Scope(seed.ORG, seed.CLASS_STAR, seed.PARENT, day, seed.TEACHER, seed.CHILD, seed.PARENT)
        args = dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, teacher=seed.TEACHER)
        record = conn.scalar(seed_text(conn, """
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,author_id,body)
            VALUES (:org,:room,:child,current_date,:teacher,:_pii_body) RETURNING id
        """, writes={'_pii_body': 'daily_records.body'}, defaults={'_pii_body': '[TEST] 010-1234-5678'}), args)
        batch = conn.scalar(text("""
            INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id)
            VALUES (:org,:room,current_date,:teacher) RETURNING id
        """), args)
        note = conn.scalar(seed_text(conn, """
            INSERT INTO daily_notes(org_id,input_id,child_id,note_date,content)
            VALUES (:org,:batch,:child,current_date,CAST(:_pii_content AS jsonb)) RETURNING id
        """, writes={'_pii_content': 'daily_notes.content'}, defaults={'_pii_content': '{"items": [{"value": "[TEST] 놀이"}]}'}), dict(args, batch=batch))
        assert ports.daily_notes(conn, seed.ORG, target, day) == []
        conn.execute(text("""
            UPDATE daily_notes SET status='sent',confirmed_by=:teacher,confirmed_at=now(),sent_at=now() WHERE id=:id
        """), dict(args, id=note))
        sent, = ports.daily_notes(conn, seed.ORG, target, day)
        assert sent["note_id"] == str(note) and sent["quote"] == "[TEST] 놀이"
        observation, = ports.child_records(conn, seed.ORG, target, day)
        assert observation["record_id"] == str(record) and observation["quote"] == "[TEST] [전화번호]"
        for read in (ports.daily_notes, ports.child_records, ports.care):
            with pytest.raises(PermissionError):
                read(conn, seed.ORG, replace(target, guardian_id=seed.PARENT_OTHER), day)
            with pytest.raises(PermissionError):
                read(conn, seed.ORG, target, day + timedelta(days=1))
        assert records.erase(conn, seed.ORG, record, str(now)) == 1
        assert records.erase(conn, seed.ORG, record) == 0
        assert conn.execute(seed_text(conn, "SELECT deleted_at,body FROM daily_records WHERE id=:id", reads=('daily_records.body',)), dict(id=record)).one() == (now, "")
        assert not ports.child_records(conn, seed.ORG, target, day)
