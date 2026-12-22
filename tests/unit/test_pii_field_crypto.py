"""[TEST] 개인정보 암호문 형식, 키 설정, 검색값과 회전."""

import base64
import hashlib
import hmac
import os
from pathlib import Path
import subprocess
import sys

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core import field_crypto as crypto
from app.core.config import load_settings
from app.core.pii_fields import FIELDS

NAME = "children.display_name"
OTHER = "users.display_name"
OLD = base64.b64encode(b"1" * 32).decode()
NEW = base64.b64encode(b"2" * 32).decode()
INDEX = base64.b64encode(b"3" * 32).decode()


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setenv("PII_KEYS", f"old:{OLD}")
    monkeypatch.setenv("PII_ACTIVE_KEY", "old")
    monkeypatch.setenv("PII_INDEX_KEY", INDEX)
    crypto.reset_keyring()
    yield
    crypto.reset_keyring()


@pytest.mark.parametrize("value", ["", "평문검사-홍길동", "enc:v1:문자열", "줄\n바꿈 😀"])
def test_column_roundtrip_and_wire_format(value):
    token = crypto.encrypt(value, field=NAME)
    assert crypto.is_encrypted(token) and token.startswith("enc:v1:old:")
    assert crypto.encrypt(value, field=NAME) != token
    raw = base64.b64decode(token.split(":")[-1], validate=True)
    assert len(raw) == 12 + len(value.encode()) + 16
    assert AESGCM(b"1" * 32).decrypt(raw[:12], raw[12:], NAME.encode()) == value.encode()
    assert crypto.decrypt(token, field=NAME) == value
    with pytest.raises(InvalidTag):
        crypto.decrypt(token, field=OTHER)
    with pytest.raises(ValueError):
        crypto.decrypt(token + "!", field=NAME)


def test_file_roundtrip_binds_field_and_rejects_tampering():
    data = bytes(range(256))
    blob = crypto.encrypt_bytes(data, field="face_gallery.embedding")
    assert blob.startswith(b"YCE1\x03old") and len(blob) == 8 + 12 + len(data) + 16
    assert crypto.decrypt_bytes(blob, field="face_gallery.embedding") == data
    with pytest.raises(InvalidTag):
        crypto.decrypt_bytes(blob, field="class_photo_faces.embedding")
    with pytest.raises(InvalidTag):
        crypto.decrypt_bytes(blob[:-1] + bytes([blob[-1] ^ 1]), field="face_gallery.embedding")


def test_only_null_can_pass_through():
    assert crypto.encrypt(None, field=NAME) is crypto.decrypt(None, field=NAME) is None
    assert crypto.rotate(None, field=NAME) is crypto.blind_index(None, field=NAME) is None
    assert not crypto.is_encrypted("평문") and not crypto.is_encrypted(None)
    for read in (crypto.decrypt, crypto.rotate):
        with pytest.raises(ValueError):
            read("평문", field=NAME)
    for blob in (b"plain", b"YCE1"):
        with pytest.raises(ValueError):
            crypto.decrypt_bytes(blob, field="face_gallery.embedding")


@pytest.mark.parametrize("name", ["PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"])
def test_missing_key_fails_closed(monkeypatch, name):
    monkeypatch.delenv(name)
    with pytest.raises(RuntimeError, match=name):
        crypto.encrypt("이름", field=NAME)


@pytest.mark.parametrize("name,value", [
    ("PII_KEYS", "old:bad!"), ("PII_KEYS", "old:YQ=="), ("PII_KEYS", "missing-separator"),
    ("PII_KEYS", f"old:{OLD},old:{NEW}"), ("PII_KEYS", f"old:{OLD}," + "가" * 86 + ":" + NEW),
    ("PII_ACTIVE_KEY", "unknown"), ("PII_INDEX_KEY", OLD), ("PII_INDEX_KEY", "bad!"),
])
def test_invalid_keys_are_rejected_without_disclosing_values(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match=name) as exc:
        crypto.keyring()
    assert value not in str(exc.value)


def test_blind_index_normalization_and_field_separation():
    number = "010-0000-4321"
    digest = crypto.blind_index(number, field="accounts.phone", normalize=crypto.normalize_phone)
    assert digest == crypto.blind_index("01000004321", field="accounts.phone", normalize=crypto.normalize_phone)
    expected = hmac.new(b"3" * 32, b"accounts.phone\x00" + b"01000004321", hashlib.sha256)
    assert digest == expected.hexdigest()
    assert digest != crypto.blind_index(number, field="invites.phone", normalize=crypto.normalize_phone)
    assert crypto.blind_index(" Ａbc ", field=NAME) == crypto.blind_index("abc", field=NAME)


def test_rotation_before_retiring_old_key(monkeypatch):
    old = crypto.encrypt("아이", field=NAME)
    before = crypto.blind_index("아이", field=NAME)
    monkeypatch.setenv("PII_KEYS", f"old:{OLD},new:{NEW}")
    monkeypatch.setenv("PII_ACTIVE_KEY", "new")
    crypto.reset_keyring()
    rotated = crypto.rotate(old, field=NAME)
    assert rotated.startswith("enc:v1:new:")
    monkeypatch.setenv("PII_KEYS", f"new:{NEW}")
    crypto.reset_keyring()
    assert crypto.decrypt(rotated, field=NAME) == "아이"
    assert crypto.blind_index("아이", field=NAME) == before
    with pytest.raises(KeyError):
        crypto.decrypt(old, field=NAME)


def test_key_command_only_prints_fresh_usable_settings(tmp_path, monkeypatch):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "apps/api"))
    command = [sys.executable, "-m", "app.maintenance.pii_keys", "new"]
    generated = []
    for _ in range(2):
        result = subprocess.run(command, cwd=tmp_path, env=env, text=True, capture_output=True, check=True)
        assert not result.stderr and not list(tmp_path.iterdir())
        lines = result.stdout.splitlines()
        values = dict(line.split("=", 1) for line in lines)
        assert len(lines) == 3 and set(values) == {"PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"}
        for name, value in values.items():
            monkeypatch.setenv(name, value)
        crypto.reset_keyring()
        ring, settings = crypto.keyring(), load_settings()
        assert list(ring.keys) == [settings.pii_active_key]
        assert settings.pii_keys == values["PII_KEYS"] and settings.pii_index_key == values["PII_INDEX_KEY"]
        assert settings.pii_keys not in repr(settings) and settings.pii_index_key not in repr(settings)
        assert repr(ring.keys[ring.active]) not in repr(ring) and repr(ring.index_key) not in repr(ring)
        generated.extend([ring.keys[ring.active], ring.index_key])
    assert len(set(generated)) == 4


def test_e1_registry_separates_search_only_and_reversible_columns():
    fields = {item.name: item for item in FIELDS}
    assert len(fields) == len(FIELDS)
    assert fields["notifications.dedupe_key"].index_only
    assert fields["children.birth_date"].kind == "date"
    for name in (NAME, OTHER, "accounts.display_name"):
        assert fields[name].kind == "text" and fields[name].index_column is None
    for name in ("accounts.phone", "phone_verifications.phone", "invites.phone"):
        assert fields[name].normalize == "phone" and fields[name].index_column == "phone_index"
    assert fields["accounts.kakao_id"].index_column == "kakao_id_index"
