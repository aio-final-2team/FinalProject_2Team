"""키 캐시 수명과 성능 측정의 순서·중앙값 판정을 검증해요."""

import base64
import json
from types import SimpleNamespace

import pytest
from cryptography.exceptions import InvalidTag

from app.core import field_crypto as crypto
from tools import pii_perf


def test_key_reset_replaces_same_id_cipher_and_keeps_aad_checks(monkeypatch):
    try:
        monkeypatch.setenv("PII_KEYS", "one:" + base64.b64encode(b"1" * 32).decode())
        monkeypatch.setenv("PII_ACTIVE_KEY", "one")
        monkeypatch.setenv("PII_INDEX_KEY", base64.b64encode(b"3" * 32).decode())
        crypto.reset_keyring()
        token = crypto.encrypt("[TEST] 아이", field="children.display_name")
        blob = crypto.encrypt_bytes(b"[TEST] face", field="face_gallery.embedding")
        monkeypatch.setenv("PII_KEYS", "one:" + base64.b64encode(b"2" * 32).decode())
        crypto.reset_keyring()
        for read, value, field in [(crypto.decrypt, token, "children.display_name"),
                                   (crypto.decrypt_bytes, blob, "face_gallery.embedding")]:
            with pytest.raises(InvalidTag):
                read(value, field=field)
        fresh = crypto.encrypt("[TEST] 아이", field="children.display_name")
        assert crypto.decrypt(fresh, field="children.display_name") == "[TEST] 아이"
        with pytest.raises(InvalidTag):
            crypto.decrypt(fresh, field="users.display_name")
    finally:
        crypto.reset_keyring()


@pytest.mark.parametrize("reverse", [False, True])
def test_perf_alternates_pairs_and_uses_median_ratio(monkeypatch, tmp_path, reverse):
    roots = {name: tmp_path / name for name in ("baseline", "current")}
    calls = []

    def run(command, **kwargs):
        root = command[command.index("--root") + 1]
        name = next(name for name, path in roots.items() if str(path) == root)
        round_number = len(calls) // 2
        calls.append(name)
        p95 = 10 if name == "baseline" else [12, 40, 11][round_number]
        return SimpleNamespace(stdout=json.dumps({"roster": {"p95_ms": p95}}))

    monkeypatch.setattr(pii_perf.subprocess, "run", run)
    monkeypatch.setattr(pii_perf, "snapshot", lambda: {"room": "[TEST] room", "loadavg": [1, 2, 3]})
    result = pii_perf.compare(roots["baseline"], roots["current"], reverse=reverse)
    first = ["current", "baseline"] if reverse else ["baseline", "current"]
    assert calls == first + first[::-1] + first
    assert result["change_percent"]["roster"] == pytest.approx(20)
    assert [pair["change_percent"]["roster"] for pair in result["rounds"]] == pytest.approx([20, 300, 10])
    assert all(set(pair["environment"]) == set(roots) for pair in result["rounds"])
