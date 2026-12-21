"""E1 행 도우미와 E2 구조·바이트 회전의 저장 계약을 확인해요."""

import pytest

from app.core import field_crypto as crypto
from app.core.pii_fields import PiiField, read_row, write_row, index_value
from app.maintenance.pii_rotate import _rotate


def test_generic_rows_cover_json_bytes_and_unknown_fields():
    plain = {"draft": {"body": "[TEST] 초안", "child_id": 42}}
    stored = write_row(plain, "cards")
    assert "[TEST]" not in str(stored)
    assert read_row(stored, "cards") == plain
    blob = write_row({"blob": b"[TEST] bytes"}, "checkpoint_writes")
    assert read_row(blob, "checkpoint_writes") == {"blob": b"[TEST] bytes"}
    assert index_value(" A ", "event_checks.event_key") != index_value("a", "event_checks.event_key")
    for action in (lambda: write_row({}, "unknown"), lambda: read_row(None, "unknown"),
                   lambda: write_row({}, "cards", "unknown")):
        with pytest.raises(KeyError):
            action()


def test_legacy_json_rotation_only_rotates_string_leaves():
    spec = PiiField("example", "payload", "json", json_keys=("body",))
    original = {"body": 7, "nested": {"body": {"body": crypto.encrypt("[TEST]", field=spec.name)}}}
    result = _rotate(original, spec)
    assert result["body"] == 7
    assert crypto.decrypt(result["nested"]["body"]["body"], field=spec.name) == "[TEST]"
