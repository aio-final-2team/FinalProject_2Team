"""[TEST] 개발의 시스템 임시 폴더와 배포의 필수 TMPDIR을 검증해요."""

from pathlib import Path
import tempfile

import pytest

from app.core import sensitive_temp
from app.core.config import load_settings


@pytest.mark.parametrize("value", [None, ""])
@pytest.mark.parametrize("run_in", ["api", "worker"])
def test_development_without_tmpdir_uses_system_temp(monkeypatch, value, run_in):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DATA_BACKEND", "db")
    monkeypatch.setenv("RUN_IN", run_in)
    monkeypatch.setenv("JWT_SECRET", "[TEST]" + "x" * 40)
    if value is None:
        monkeypatch.delenv("TMPDIR", raising=False)
    else:
        monkeypatch.setenv("TMPDIR", value)
    assert sensitive_temp.directory() == Path(tempfile.gettempdir()).resolve(strict=True)
    assert load_settings().run_in == run_in


@pytest.mark.parametrize("value", [None, ""])
@pytest.mark.parametrize("environment", ["production", "prod", "PRODUCTION"])
@pytest.mark.parametrize("run_in", ["api", "worker"])
def test_deployment_without_tmpdir_refuses_startup(monkeypatch, value, environment, run_in):
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("ALLOW_MOCK_SMS", "true")  # 시험용 가상 문자, 외부 발송 없음.
    monkeypatch.setenv("DATA_BACKEND", "db")
    monkeypatch.setenv("RUN_IN", run_in)
    monkeypatch.setenv("JWT_SECRET", "[TEST]" + "x" * 40)
    if value is None:
        monkeypatch.delenv("TMPDIR", raising=False)
    else:
        monkeypatch.setenv("TMPDIR", value)
    with pytest.raises(RuntimeError, match="TMPDIR"):
        sensitive_temp.directory()
    with pytest.raises(RuntimeError, match="TMPDIR"):
        load_settings()
