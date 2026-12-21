"""이미 변환된 DB 재기동·NULL·잠금·이력 재사용·QA 복제 경계를 검사해요."""

import base64
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from alembic import command
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from app.core import field_crypto as crypto
from app.core.care import unregistered_pickup_key
from app.core.pii_fields import PiiField
from app.maintenance import pii_rotate
from app.mock import seed
from db.seeds.pii import seed_event_write, seed_text

pytestmark = pytest.mark.usefixtures("pii_migration_vectors")


def test_default_mock_with_empty_keys_keeps_one_director_warning():
    script = '''
from fastapi.testclient import TestClient
from app.main import app
from app.mock import store
from tests.integration.api.test_care_requests import create, decide, notices
store.reset()
with TestClient(app) as client:
    def login(name):
        response = client.post('/api/v1/auth/login', json={'login_id': name, 'password': store.seed.DEMO_PASSWORD})
        assert response.status_code == 200
        return {'Authorization': 'Bearer ' + response.json()['access_token']}
    parent, teacher = login('parent01'), login('teacher01')
    response = create(client, parent, 'pickup', pickup_guardian_id=None,
                      pickup_name='[TEST] 인계자', pickup_relation='이모')
    assert response.status_code == 202, response.text
    rid = response.json()['request']['id']
    for _ in range(2):
        response = decide(client, teacher, rid)
        assert response.status_code == 200, response.text
    warnings = [n for n in notices('mock', rid) if n['dedupe_key'].startswith('unregistered_pickup:h1:')]
    assert len(warnings) == 1
    assert warnings[0]['recipient_id'] == store.seed.DIRECTOR
print('[TEST] empty-key mock legacy: one director warning')
'''
    env = {**os.environ, "PII_KEYS": "", "PII_ACTIVE_KEY": "", "PII_INDEX_KEY": "",
           "DATA_BACKEND": "mock", "AGENT_DESIGN": "legacy", "PYTHONPATH": "apps/api:."}
    result = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr + result.stdout
    assert result.stdout.strip() == "[TEST] empty-key mock legacy: one director warning"


@pytest.mark.parametrize("process", ["api", "worker", "beat"])
def test_head_restart_requires_all_keys(seeded_db, process):
    env = {**os.environ, "DATA_BACKEND": "db", "SEED_DEMO": "false", "QA_TOOLS": "false",
           "PYTHONPATH": "apps/api:.", "PATH": str(Path(sys.executable).parent) + ":" + os.environ["PATH"]}
    args = (["bash", "apps/api/entrypoint.sh", sys.executable, "-c", "print('[TEST] READY')"] if process == "api"
            else [sys.executable, "-m", "celery", "-A", "app.worker:celery_app", process, "--help"])
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0057"
    ready = subprocess.run(args, env=env, capture_output=True, text=True)
    assert ready.returncode == 0, ready.stderr
    for missing in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"):
        result = subprocess.run(args, env={**env, missing: ""}, capture_output=True, text=True)
        assert result.returncode != 0 and "PII_KEYS·PII_ACTIVE_KEY·PII_INDEX_KEY" in result.stderr
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0057"


def test_rotation_preserves_sql_null_and_json_null(seeded_db, monkeypatch):
    with seeded_db.begin() as connection:
        connection.execute(text("CREATE TABLE pii_nullable(id bigint PRIMARY KEY, payload jsonb, embedding bytea)"))
        connection.execute(text("INSERT INTO pii_nullable VALUES (1,CAST(:payload AS jsonb),:blob),(2,NULL,NULL),(3,'null',NULL)"),
                           {"payload": json.dumps({"body": crypto.encrypt("[TEST]", field="pii_nullable.payload")}),
                            "blob": crypto.encrypt_bytes(b"[TEST]", field="pii_nullable.embedding")})
    monkeypatch.setattr(pii_rotate, "FIELDS", (PiiField("pii_nullable", "payload", "json", json_keys=("body",)),
                                              PiiField("pii_nullable", "embedding", "bytes")))
    monkeypatch.setenv("PII_KEYS", os.environ["PII_KEYS"] + ",next:" + base64.b64encode(b"C" * 32).decode())
    monkeypatch.setenv("PII_ACTIVE_KEY", "next")
    crypto.reset_keyring()
    try:
        with seeded_db.begin() as connection:
            assert pii_rotate.rotate_database(connection, batch_size=1) == {"rotated": 2, "reindexed": 0}
            assert list(connection.execute(text("SELECT id,payload IS NULL,embedding IS NULL FROM pii_nullable ORDER BY id"))) == [
                (1, False, False), (2, True, True), (3, False, True)]
            row = connection.execute(text("SELECT * FROM pii_nullable WHERE id=1")).mappings().one()
            assert row["payload"]["body"].startswith("enc:v1:next:")
            assert crypto.decrypt_bytes(row["embedding"], field="pii_nullable.embedding") == b"[TEST]"
    finally:
        crypto.reset_keyring()
        with seeded_db.begin() as connection:
            connection.execute(text("DROP TABLE pii_nullable"))


def test_name_checks_reject_direct_plaintext_and_migrations_lock_tables(seeded_db, alembic_config):
    with seeded_db.begin() as connection:
        connection.execute(text("INSERT INTO accounts(display_name,is_active) VALUES (:name,false)"),
                           {"name": crypto.encrypt("[TEST] 제약 확인", field="accounts.display_name")})
    for table, column in (("accounts", "display_name"), ("children", "display_name"),
                          ("children", "birth_date"), ("users", "display_name")):
        with pytest.raises(IntegrityError):
            with seeded_db.begin() as connection:
                connection.execute(text(f"UPDATE {table} SET {column}='[TEST] plaintext'"))
    locks = []

    def inspect_lock(connection, cursor, statement, params, context, many):
        if statement.startswith("LOCK TABLE"):
            locks.append(statement)

    event.listen(seeded_db, "before_cursor_execute", inspect_lock)
    try:
        command.downgrade(alembic_config, "0049")
        command.upgrade(alembic_config, "head")
    finally:
        event.remove(seeded_db, "before_cursor_execute", inspect_lock)
    assert locks.count("LOCK TABLE accounts, children, users IN SHARE ROW EXCLUSIVE MODE") == 2
    assert locks.count("LOCK TABLE notifications IN SHARE ROW EXCLUSIVE MODE") == 2


def test_history_once_per_request_and_invalid_snapshot_fails_closed(seeded_db, alembic_config):
    with seeded_db.begin() as connection:
        req = connection.execute(text("SELECT * FROM requests WHERE type='pickup' LIMIT 1")).mappings().one()
        for snapshot in (None, [], "bad", {"pickup_name": "[TEST] one", "pickup_relation": "이모"},
                         {"pickup_name": "[TEST] two", "pickup_relation": "고모"}):
            seed_event_write(connection, "INSERT INTO events(org_id,request_id,actor_type,action,detail,secure_detail) "
                                    "VALUES (:org,:request,'system','checked',CAST(:detail AS jsonb),:secure_detail)",
                               {"org": req["org_id"], "request": req["id"],
                                "detail": json.dumps({"unregistered_pickup": True, "pickup_snapshot": snapshot})})
            if isinstance(snapshot, dict):
                connection.execute(seed_text(connection, "INSERT INTO notifications(org_id,request_id,recipient_id,kind,title,dedupe_key) "
                                        "VALUES (:org,:request,:user,'care_requested',:title,:key)", writes={"title": "notifications.title"}),
                                   {"org": req["org_id"], "request": req["id"], "user": req["requester_id"],
                                    "title": "[TEST]", "key": unregistered_pickup_key(req["id"], snapshot)})
    queries, locks = [], []

    def inspect_sql(connection, cursor, statement, params, context, many):
        if "SELECT detail->'pickup_snapshot'" in statement or "AS detail FROM events" in statement:
            queries.append(statement)
        if statement.startswith("LOCK TABLE"):
            locks.append(statement)

    event.listen(seeded_db, "before_cursor_execute", inspect_sql)
    try:
        with seeded_db.begin() as connection:
            pii_rotate.rotate_database(connection, reindex=True, batch_size=1)
        assert len(queries) == 1
        assert any('"events"' in lock for lock in locks)
        queries.clear()
        command.downgrade(alembic_config, "0051")
        assert len(queries) == 1
        command.upgrade(alembic_config, "head")
        with seeded_db.begin() as connection:
            connection.execute(text("DELETE FROM events WHERE request_id=:id"), {"id": req["id"]})
            before = connection.scalar(text("SELECT display_name FROM children WHERE id=:id"), {"id": seed.CHILD})
        with pytest.raises(RuntimeError, match="원본 이력"):
            with seeded_db.begin() as connection:
                pii_rotate.rotate_database(connection, reindex=True)
        with seeded_db.connect() as connection:
            assert connection.scalar(text("SELECT display_name FROM children WHERE id=:id"), {"id": seed.CHILD}) == before
        with pytest.raises(RuntimeError, match="원본 이력"):
            command.downgrade(alembic_config, "0051")
    finally:
        event.remove(seeded_db, "before_cursor_execute", inspect_sql)


def test_prefix_matching_is_literal_and_unknown_index_only_is_rejected(seeded_db, alembic_config, monkeypatch):
    key = "unregisteredXpickup:[TEST] unchanged"
    with seeded_db.begin() as connection:
        connection.execute(seed_text(connection, "INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key) "
                                "SELECT org_id,id,'care_requested',:title,:key FROM users LIMIT 1", writes={"title": "notifications.title"}), {"title": "[TEST]", "key": key})
    command.downgrade(alembic_config, "0051")
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE dedupe_key=:key"), {"key": key}) == 1
        monkeypatch.setattr(pii_rotate, "FIELDS", (PiiField("unknown", "key", "text", index_column="key"),))
        with pytest.raises(NotImplementedError):
            pii_rotate.rotate_database(connection)


def test_revoke_reads_only_status_and_keeps_response(seeded_db, db_client, monkeypatch):
    from app import backend
    from app.core.auth import issue_token
    from app.core.users import get_member
    from app.modules.accounts import invites

    monkeypatch.setattr(backend, "invites", invites)
    headers = {"Authorization": "Bearer " + issue_token(get_member(seed.TEACHER))}
    response = db_client.post("/api/v1/invites", headers=headers,
                              json={"kind": "guardian", "phone": "01099994321", "child_id": str(seed.CHILD), "relation": "mother"})
    assert response.status_code == 201, response.text
    invite_id = response.json()["invite"]["id"]
    queries = []

    def capture(connection, cursor, statement, params, context, many):
        if "FROM invites" in statement:
            queries.append(statement)

    event.listen(seeded_db, "before_cursor_execute", capture)
    try:
        response = db_client.delete(f"/api/v1/invites/{invite_id}", headers=headers)
    finally:
        event.remove(seeded_db, "before_cursor_execute", capture)
    assert response.status_code == 204 and response.content == b""
    assert queries and all("phone" not in query and "code_hash" not in query for query in queries)


def test_qa_copy_converts_one_way_key_but_preserves_ciphertext(monkeypatch):
    qa = importlib.import_module("db.seeds.qa_orgs")
    captured = {}

    class Connection:
        def execute(self, statement, rows):
            captured.update(json.loads(rows[0]["row"]))

        def scalar(self, *args):
            return 0

    monkeypatch.setattr(qa, "INSERT_ORDER", ("notifications",))
    monkeypatch.setattr(qa, "photos", lambda *args: None)
    monkeypatch.setattr(importlib.import_module("db.seeds.signup_states"), "seed_signup_states", lambda *args: None)
    original = {"id": 1, "org_id": seed.ORG, "dedupe_key": "event:" + str(seed.CHILD)}
    qa.populate(Connection(), qa.QA_ORGS[0], {"notifications": [original]})
    assert captured["dedupe_key"].startswith(qa.QA_ORGS[0]["tag"] + ":event:")
    assert str(seed.CHILD) not in captured["dedupe_key"]
