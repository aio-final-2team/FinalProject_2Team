"""암호 파싱·저장 도우미·운영 출력의 검수 경계를 검증해요."""

import base64
from contextlib import contextmanager
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys

import pytest

from app.core import field_crypto as crypto
from app.core.pii_fields import read_row, write_row
from app.maintenance import pii_rotate
from tools import pii_perf


@pytest.fixture(autouse=True)
def reset_keys():
    crypto.reset_keyring()
    yield
    crypto.reset_keyring()


@pytest.mark.parametrize("token", ["enc:v1:test", "enc:v1::", "enc:v1:test:",
                                  "enc:v1:test:!", "enc:v1:test:" + base64.b64encode(b"x" * 27).decode()])
def test_malformed_text_is_value_error(token):
    with pytest.raises(ValueError):
        crypto.decrypt(token, field="users.display_name")


@pytest.mark.parametrize("blob", [b"YCE1", b"YCE1\0" + b"x" * 28, b"YCE1\1k" + b"x" * 27,
                                 b"YCE1\1\xff" + b"x" * 28])
def test_malformed_bytes_is_value_error(blob):
    with pytest.raises(ValueError):
        crypto.decrypt_bytes(blob, field="face_gallery.embedding")


@pytest.mark.parametrize("kid", ["k 1", "한글", "k" * 65, "k:1", ""])
def test_key_ids_are_bounded_ascii(monkeypatch, kid):
    monkeypatch.setenv("PII_KEYS", kid + ":" + base64.b64encode(b"A" * 32).decode())
    with pytest.raises(RuntimeError, match="PII_KEYS"):
        crypto.keyring()


def test_duplicate_key_bytes_and_non_ascii_phone(monkeypatch):
    key = base64.b64encode(b"A" * 32).decode()
    monkeypatch.setenv("PII_KEYS", f"first:{key},alias:{key}")
    monkeypatch.setenv("PII_ACTIVE_KEY", "first")
    with pytest.raises(RuntimeError, match="PII_KEYS"):
        crypto.keyring()
    assert crypto.normalize_phone("０１０-12²3-45678") == "12345678"


@pytest.mark.parametrize("table", ["accounts", "invites", "phone_verifications"])
@pytest.mark.parametrize("phone", ["010-1234-5678", "０１０12345678", "01112345678", "0101234567", "01012345678\n"])
def test_storage_phone_requires_canonical_form(table, phone):
    with pytest.raises(ValueError, match="전화번호"):
        write_row({"phone": phone}, table)


def test_unknown_tables_explicit_columns_alias_fields_and_datetime_fail():
    for row in ({}, None):
        with pytest.raises(KeyError):
            read_row(row, "childrens")
        with pytest.raises(KeyError):
            read_row(row, name="children.dispay_name")
    with pytest.raises(KeyError):
        write_row({"display_name": "[TEST]"}, "childrens")
    with pytest.raises(KeyError):
        write_row({"display_name": "[TEST]"}, "children", "dispay_name")
    with pytest.raises(ValueError, match="날짜"):
        write_row({"birth_date": datetime(2021, 2, 17)}, "children")


def test_next_key_prints_one_key_and_no_search_key(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(Path("apps/api").resolve())}
    result = subprocess.run([sys.executable, "-m", "app.maintenance.pii_keys", "next"], cwd=tmp_path,
                            env=env, capture_output=True, text=True, check=True)
    [line] = result.stdout.splitlines()
    kid, key = line.split(":")
    assert kid.startswith("k") and len(base64.b64decode(key, validate=True)) == 32
    assert "PII_" not in result.stdout and result.stderr == "" and not list(tmp_path.iterdir())


def test_snapshot_uses_only_neutral_host_fields(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("외부 명령 호출"))
    data = pii_perf.snapshot()
    assert set(data) == {"at", "loadavg", "cpu_count", "mem_available_gb"}
    assert data["cpu_count"] > 0 and data["mem_available_gb"] > 0


def test_rotation_error_has_safe_category_class_and_field(monkeypatch, capsys):
    @contextmanager
    def transaction():
        yield None

    def broken(*args, **kwargs):
        error = ValueError("[TEST] secret-key /private/path plaintext")
        error.pii_category, error.pii_target = "복호화", "children.display_name"
        raise error

    monkeypatch.setattr(pii_rotate, "transaction", transaction)
    monkeypatch.setattr(pii_rotate, "rotate_database", broken)
    monkeypatch.setattr(sys, "argv", ["pii_rotate"])
    with pytest.raises(SystemExit) as exc:
        pii_rotate.main()
    output = capsys.readouterr()
    assert exc.value.code == 1 and output.out == ""
    assert output.err == "개인정보 회전을 취소했어요. 범주=복호화 예외=ValueError 대상=children.display_name\n"
