"""두 키에서 옛 키를 빼는 회전과 SSOT·바이트·실패 시 원자성을 검증해요."""

import base64
import json
import os
import subprocess
import sys

import pytest
from cryptography.exceptions import InvalidTag
from sqlalchemy import text

from app.core import field_crypto as crypto
from app.core.care import unregistered_pickup_key
from app.core.pii_fields import FIELDS, PiiField, index_value, decode_value
from app.maintenance import pii_rotate
from app.mock import seed


def set_keys(monkeypatch, active="next", old=True):
    monkeypatch.setenv("PII_KEYS", (os.environ["PII_KEYS"] + "," if old else "") +
                       "next:" + base64.b64encode(b"C" * 32).decode())
    monkeypatch.setenv("PII_ACTIVE_KEY", active)
    crypto.reset_keyring()


@pytest.fixture(autouse=True)
def reset_keys(seeded_db):
    with seeded_db.begin() as connection:
        connection.execute(text("DELETE FROM accounts"))
        connection.execute(text("DELETE FROM phone_verifications"))
    yield
    crypto.reset_keyring()


def test_all_fields_rotate_reindex_and_old_key_removal(seeded_db, monkeypatch, tmp_path):
    from app.modules.accounts import accounts
    person = accounts.create_account("01088884321", "[TEST] 회전", "[TEST] hash", "CaseExact")
    with seeded_db.begin() as connection:
        connection.execute(text('CREATE TABLE pii_bytes(id bigint PRIMARY KEY,embedding bytea,payload jsonb)'))
        connection.execute(text('INSERT INTO pii_bytes VALUES (17,:bytes,CAST(:payload AS jsonb))'),
            {"id": person.id, "bytes": crypto.encrypt_bytes(b"[TEST] face", field="pii_bytes.embedding"),
             "payload": json.dumps({"id": str(person.id), "nested": [{"body": crypto.encrypt("[TEST] body", field="pii_bytes.payload")} ]})})
    fields = FIELDS + (PiiField("pii_bytes", "embedding", "bytes"),
                       PiiField("pii_bytes", "payload", "json", json_keys=("body",)))
    monkeypatch.setattr(pii_rotate, "FIELDS", fields)
    set_keys(monkeypatch)
    try:
        with seeded_db.begin() as connection:
            counts = pii_rotate.rotate_database(connection, batch_size=7, reindex=True)
        assert counts["rotated"] > 20 and counts["reindexed"] > 0
        set_keys(monkeypatch, old=False)
        with seeded_db.connect() as connection:
            for spec in FIELDS:
                if spec.index_only:
                    continue
                if not connection.scalar(text("SELECT to_regclass(:table)"), {"table": spec.table}):
                    continue
                for value in connection.scalars(text(f'SELECT "{spec.column}" FROM "{spec.table}"')):
                    if value is not None:
                        decode_value(value, spec)
                        if spec.kind in ("text", "date"):
                            assert value.startswith("enc:v1:next:")
                        elif spec.kind == "json":
                            assert "enc:v1:test:" not in json.dumps(value)
                        elif spec.kind == "bytes":
                            assert bytes(value).startswith(crypto.FILE_MAGIC + b"\x04next")
            row = connection.execute(text("SELECT * FROM pii_bytes")).mappings().one()
            assert crypto.decrypt_bytes(row["embedding"], field="pii_bytes.embedding") == b"[TEST] face"
            assert row["payload"]["id"] == str(person.id)
            assert crypto.decrypt(row["payload"]["nested"][0]["body"], field="pii_bytes.payload") == "[TEST] body"
        assert accounts.by_kakao("CaseExact").id == person.id
        # 실제 모듈 CLI도 값을 출력하지 않고 완료 수만 출력해요.
        result = subprocess.run([sys.executable, "-m", "app.maintenance.pii_rotate", "--batch-size", "5"],
            capture_output=True, text=True, env={**os.environ, "PYTHONPATH": "apps/api"})
        assert result.returncode == 0, result.stderr
        assert result.stdout.startswith("rotated=") and result.stdout.count("\n") == 1
        assert "[TEST] 회전" not in result.stdout + result.stderr
    finally:
        with seeded_db.begin() as connection:
            connection.execute(text("DROP TABLE pii_bytes"))


def test_rotation_rolls_back_on_plaintext_or_wrong_aad(seeded_db, monkeypatch):
    with seeded_db.begin() as connection:
        before = connection.scalar(text("SELECT display_name FROM children WHERE id=:id"), {"id": seed.CHILD})
        connection.execute(text("UPDATE users SET display_name=:value WHERE id=:id"),
                           {"id": seed.TEACHER, "value": crypto.encrypt("[TEST] wrong AAD", field="accounts.display_name")})
    set_keys(monkeypatch)
    with pytest.raises(InvalidTag):
        with seeded_db.begin() as connection:
            pii_rotate.rotate_database(connection, batch_size=1)
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT display_name FROM children WHERE id=:id"), {"id": seed.CHILD}) == before


def test_index_key_change_rebuilds_dedupe_from_historical_snapshot(seeded_db, monkeypatch):
    from app.modules.requests.events import record
    snapshot = {"pickup_name": "[TEST] First", "pickup_relation": "이모"}
    with seeded_db.begin() as connection:
        req = connection.execute(text("SELECT * FROM requests WHERE type='pickup' LIMIT 1")).mappings().one()
        event = record(connection, req, "checked", unregistered_pickup=True, pickup_snapshot=snapshot)
        key = unregistered_pickup_key(req["id"], snapshot)
        connection.execute(text("UPDATE requests SET care_detail='{}' WHERE id=:id"), {"id": req["id"]})
    previous = crypto.keyring().index_key
    monkeypatch.setenv("PII_INDEX_KEY", base64.b64encode(b"D" * 32).decode())
    crypto.reset_keyring()
    with pytest.raises(RuntimeError, match="원본 이력"):
        with seeded_db.begin() as connection:
            pii_rotate.rotate_database(connection, reindex=True)
    with seeded_db.begin() as connection:
        pii_rotate.rotate_database(connection, reindex=True, previous_index_key=previous, batch_size=2)
        saved = connection.scalar(text("SELECT dedupe_key FROM notifications WHERE request_id=:id AND dedupe_key LIKE 'unregistered_pickup:%'"),
                                  {"id": req["id"]})
        assert saved != key and saved == unregistered_pickup_key(req["id"], snapshot)
        assert index_value("01012345678", "accounts.phone") != key
        assert event is not None


@pytest.mark.parametrize("argument", ["--batch-size=0", "--batch-size=-1", "--reindex"])
def test_cli_missing_keys_and_invalid_batches_reveal_no_values(seeded_db, argument):
    env = {k: v for k, v in os.environ.items() if k not in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY")}
    result = subprocess.run([sys.executable, "-m", "app.maintenance.pii_rotate", argument],
        capture_output=True, text=True, env={**env, "PYTHONPATH": "apps/api"})
    assert result.returncode == 1 and result.stdout == ""
    assert result.stderr == "개인정보 회전을 취소했어요. 범주=설정 예외=RuntimeError 대상=-\n"
