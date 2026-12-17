"""[TEST] 키 없는 mock의 공통 임시 키와 DB·부분 설정의 실패 경계를 확인해요."""

import base64
import hashlib
import os
import subprocess
import sys

import pytest
from cryptography.exceptions import InvalidTag

from app.core import field_crypto as crypto

KEYS = ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY")
VALUES = ("test:" + base64.b64encode(b"A" * 32).decode(), "test", base64.b64encode(b"B" * 32).decode())


@pytest.fixture(autouse=True)
def empty_mock(monkeypatch):
    monkeypatch.setenv("DATA_BACKEND", "mock")
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)
    crypto.reset_keyring()
    yield
    crypto.reset_keyring()


@pytest.mark.parametrize("backend", [None, "mock"])
@pytest.mark.parametrize("empty", [None, ""])
def test_empty_mock_reuses_separate_keys_without_persisting_them(monkeypatch, tmp_path, capsys, backend, empty):
    if backend is None:
        monkeypatch.delenv("DATA_BACKEND")
    if empty == "":
        for name in KEYS:
            monkeypatch.setenv(name, empty)
    monkeypatch.chdir(tmp_path)
    before = dict(os.environ)
    ring = crypto.keyring()
    assert ring is crypto.keyring()
    assert len(ring.keys) == 1 and ring.active in ring.keys
    cipher_key = ring.keys[ring.active]
    assert len(cipher_key) == len(ring.index_key) == 32 and cipher_key != ring.index_key
    assert repr(cipher_key) not in repr(ring) and repr(ring.index_key) not in repr(ring)
    token = crypto.encrypt("[TEST] 이름", field="children.display_name")
    blob = crypto.encrypt_bytes(b"[TEST] face", field="face_gallery.embedding")
    assert token.startswith("enc:v1:") and blob.startswith(b"YCE1")
    assert crypto.decrypt(token, field="children.display_name") == "[TEST] 이름"
    assert crypto.decrypt_bytes(blob, field="face_gallery.embedding") == b"[TEST] face"
    assert crypto.decrypt(crypto.rotate(token, field="children.display_name"), field="children.display_name") == "[TEST] 이름"
    digest = crypto.blind_index("010-0000-4321", field="accounts.phone", normalize=crypto.normalize_phone)
    assert digest == crypto.blind_index("01000004321", field="accounts.phone", normalize=crypto.normalize_phone)
    with pytest.raises(InvalidTag):
        crypto.decrypt(token, field="users.display_name")
    with pytest.raises(InvalidTag):
        crypto.decrypt_bytes(blob, field="class_photo_faces.embedding")
    with pytest.raises(ValueError):
        crypto.decrypt("[TEST] 평문", field="children.display_name")
    with pytest.raises(ValueError):
        crypto.decrypt_bytes(b"[TEST] plain", field="face_gallery.embedding")
    assert dict(os.environ) == before and not list(tmp_path.iterdir())
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("backend,mask", [(backend, mask) for backend in ("mock", "db")
                                         for mask in range(7) if backend == "db" or mask])
def test_db_and_partial_mock_keys_never_use_temporary_keys(monkeypatch, backend, mask):
    monkeypatch.setenv("DATA_BACKEND", backend)
    for bit, (name, value) in enumerate(zip(KEYS, VALUES, strict=True)):
        monkeypatch.setenv(name, value if mask & (1 << bit) else "")
    with pytest.raises(RuntimeError, match="PII_KEYS·PII_ACTIVE_KEY·PII_INDEX_KEY"):
        crypto.keyring()


@pytest.mark.parametrize("backend", ["mock", "db"])
def test_complete_explicit_settings_keep_the_configured_keys(monkeypatch, backend):
    monkeypatch.setenv("DATA_BACKEND", backend)
    for name, value in zip(KEYS, VALUES, strict=True):
        monkeypatch.setenv(name, value)
    ring = crypto.keyring()
    assert ring.active == "test" and ring.keys == {"test": b"A" * 32} and ring.index_key == b"B" * 32


def test_new_process_gets_new_keys_and_does_not_inherit_generated_environment():
    ring = crypto.keyring()
    script = '''
import hashlib, os
from app.core.field_crypto import keyring
ring = keyring()
assert all(name not in os.environ for name in ('PII_KEYS', 'PII_ACTIVE_KEY', 'PII_INDEX_KEY'))
for key in (ring.keys[ring.active], ring.index_key):
    print(hashlib.sha256(key).hexdigest())
'''
    env = {**os.environ, "PYTHONPATH": "apps/api:."}
    runs = [subprocess.run([sys.executable, "-c", script], env=env, text=True, capture_output=True, check=True)
            for _ in range(2)]
    digests = [hashlib.sha256(key).hexdigest() for key in (ring.keys[ring.active], ring.index_key)]
    for result in runs:
        assert not result.stderr
        digests.extend(result.stdout.splitlines())
    assert len(digests) == len(set(digests)) == 6


def test_mock_notifications_use_the_shared_blind_index():
    from app.core.care import unregistered_pickup_key
    from app.mock import store

    store.reset()
    from app.mock import notifications

    assert notifications.unregistered_pickup_key is unregistered_pickup_key
    snapshot = {"pickup_name": "[TEST] 인계자", "pickup_relation": "이모"}
    assert notifications.unregistered_pickup_key("request", snapshot) == unregistered_pickup_key("request", snapshot)
