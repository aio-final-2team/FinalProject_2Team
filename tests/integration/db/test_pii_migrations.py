"""기존 평문·501행 경계·원본 이력과 키 누락 시 전체 이전 취소를 검증해요."""

import json

import pytest
from alembic import command
from sqlalchemy import text

from app.core import field_crypto as crypto
from app.core.care import unregistered_pickup_key
from app.core.pii_fields import FIELDS
from db.seeds.pii import seed_text

# E1 왕복 검사는 E1 소유 열의 DB 원문을 비교해요. E2 열은 별도 왕복 시험에서 다뤄요.
FIELDS = tuple(f for f in FIELDS if f.table in ("children", "users", "accounts", "invites", "phone_verifications") or f.index_only)

pytestmark = pytest.mark.usefixtures("pii_migration_vectors")


def snapshot(connection):
    return {spec.name: [tuple(row) for row in connection.execute(text(
        f'SELECT id,"{spec.column}" FROM "{spec.table}" ORDER BY id'))] for spec in FIELDS}


def test_plaintext_upgrade_downgrade_and_preserved_deduplication(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0049")
    with seeded_db.begin() as connection:
        req = connection.execute(text("SELECT * FROM requests WHERE type='pickup' LIMIT 1")).mappings().one()
        identities = [{"pickup_name": f"[TEST] 인계 {i}", "pickup_relation": "이모"} for i in range(501)]
        for identity in identities:
            source = json.dumps([identity["pickup_name"], identity["pickup_relation"]], ensure_ascii=False, separators=(",", ":"))
            connection.execute(text("""INSERT INTO events(org_id,request_id,actor_type,action,detail)
                VALUES (:org,:request,'system','checked',CAST(:detail AS jsonb))"""),
                {"org": req["org_id"], "request": req["id"],
                 "detail": json.dumps({"unregistered_pickup": True, "pickup_snapshot": identity})})
            connection.execute(text("""INSERT INTO notifications(org_id,request_id,recipient_id,kind,title,dedupe_key)
                VALUES (:org,:request,:user,'care_requested','[TEST]',:key)"""),
                {"org": req["org_id"], "request": req["id"], "user": req["requester_id"],
                 "key": f"unregistered_pickup:{req['id']}:{source}"})
        before = snapshot(connection)
    command.upgrade(alembic_config, "head")
    with seeded_db.begin() as connection:
        for spec in FIELDS:
            if not spec.index_only:
                for value in connection.scalars(text(f'SELECT "{spec.column}" FROM "{spec.table}"')):
                    assert value is None or value.startswith("enc:v1:")
        assert connection.scalar(text("SELECT count(*) FROM notifications WHERE dedupe_key LIKE 'unregistered_pickup:h1:%'")) == 501
        # 이미 있던 키로 재시도해도 같은 UNIQUE가 두 번째 알림을 막아요.
        result = connection.execute(seed_text(connection, """INSERT INTO notifications(org_id,request_id,recipient_id,kind,title,dedupe_key)
            VALUES (:org,:request,:user,'care_requested',:title,:key) ON CONFLICT(dedupe_key) DO NOTHING""", writes={"title": "notifications.title"}),
            {"org": req["org_id"], "request": req["id"], "user": req["requester_id"],
             "title": "[TEST]", "key": unregistered_pickup_key(req["id"], identities[0])})
        assert result.rowcount == 0
    command.downgrade(alembic_config, "0049")
    with seeded_db.connect() as connection:
        assert snapshot(connection) == before
    command.upgrade(alembic_config, "head")


@pytest.mark.parametrize("revision,previous", [("0050", "0049"), ("0051", "0050"), ("0052", "0051")])
@pytest.mark.parametrize("missing", ["PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"])
def test_each_upgrade_requires_keys(seeded_db, alembic_config, monkeypatch, revision, previous, missing):
    command.downgrade(alembic_config, previous)
    with monkeypatch.context() as patch:
        patch.delenv(missing)
        crypto.reset_keyring()
        try:
            with pytest.raises(RuntimeError, match="PII_KEYS"):
                command.upgrade(alembic_config, revision)
        finally:
            crypto.reset_keyring()
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == previous
    command.upgrade(alembic_config, "head")


def test_dedupe_downgrade_missing_history_rolls_back(seeded_db, alembic_config):
    with seeded_db.begin() as connection:
        connection.execute(text("""INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key)
            SELECT org_id,id,'care_requested',:title,:key FROM users LIMIT 1"""),
            {"title": crypto.encrypt("[TEST]", field="notifications.title"), "key": "unregistered_pickup:h1:" + "0" * 64})
        before = snapshot(connection)
    with pytest.raises(RuntimeError, match="원본 이력"):
        command.downgrade(alembic_config, "0051")
    with seeded_db.connect() as connection:
        assert snapshot(connection) == before
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0060"
