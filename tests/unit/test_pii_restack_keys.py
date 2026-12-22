"""[TEST] mock 초기화 이력이 DB의 명시 키 요구를 풀지 않아요."""
import pytest

from app.core import field_crypto as crypto


@pytest.mark.parametrize("backend", ["db", "mock"])
def test_enabled_mock_keys_still_require_explicit_keys_for_database(monkeypatch, backend):
    for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_BACKEND", backend)
    monkeypatch.setattr(crypto, "_ephemeral", False)
    crypto.enable_ephemeral_keys()
    try:
        if backend == "db":
            with pytest.raises(RuntimeError, match="PII_KEYS"):
                crypto.keyring()
        else:
            assert crypto.keyring().active == "mock"
    finally:
        crypto.reset_keyring()
