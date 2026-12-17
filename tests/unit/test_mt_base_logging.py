"""[TEST] 외부 장애와 기록 장애가 응답에 미치는 영향과 로그 노출 범위."""

import logging
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
import yaml

from agents import llm
from app.core import ai_runs, business_verifier, config, kakao, request_id
from app.core.errors import ApiError
from app.modules.documents import public_sources

PRIVATE = "[TEST] 비공개 사업자 값과 응답"


@pytest.fixture
def trace():
    token = request_id.active_trace_id.set("test-request")
    try:
        yield
    finally:
        request_id.active_trace_id.reset(token)


def check_log(caplog, source, kind):
    records = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(records) == 1
    line = records[0].getMessage()
    assert f"error_type={kind}" in line and "trace_id=test-request" in line
    assert line.split(f"where={source}.py:")[1].split()[0].isdigit()
    assert not records[0].exc_info and len(line.splitlines()) == 1 and PRIVATE not in caplog.text


@pytest.mark.parametrize("status,code", [(400, "KAKAO_AUTH_FAILED"), (503, "KAKAO_UNAVAILABLE"),
                                          (200, "KAKAO_UNAVAILABLE")])
def test_kakao_failure_one_line_with_existing_status(trace, monkeypatch, caplog, status, code):
    uri = "https://localhost.invalid/redirect"
    monkeypatch.setattr(kakao, "settings", replace(kakao.settings, kakao_provider="kakao", kakao_redirect_uris=(uri,)))
    state = kakao.authorize_url(uri)["state"]
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(status, json={"message": PRIVATE}))) as http:
        with pytest.raises(ApiError) as caught:
            kakao.identity(PRIVATE, uri, state, http=http)
    assert (caught.value.status, caught.value.code) == (401 if status == 400 else 503, code)
    check_log(caplog, "kakao", "KeyError" if status == 200 else "HTTPStatusError")


def test_verifier_failure_trace_and_no_key(trace, monkeypatch, caplog):
    monkeypatch.setattr(business_verifier, "settings", replace(
        config.settings, business_verifier="nts", nts_api_key="test-private-key"))

    def fail(req):
        raise httpx.ReadTimeout(PRIVATE, request=req)

    with httpx.Client(transport=httpx.MockTransport(fail)) as http, pytest.raises(ApiError) as caught:
        business_verifier.verify(name=PRIVATE, business_no="0000000001", opened_on=date.today(),
                                 representative_name=PRIVATE, http=http)
    assert (caught.value.status, caught.value.code) == (503, "VERIFIER_UNAVAILABLE")
    check_log(caplog, "business_verifier", "ReadTimeout")
    assert "test-private-key" not in caplog.text


def test_legacy_public_failure_keeps_none(trace, caplog):
    def fail(value):
        raise ConnectionError(value)

    assert public_sources.legacy_source(lambda: None) is None
    assert public_sources.legacy_source(fail, PRIVATE) is None
    check_log(caplog, "public_sources", "ConnectionError")


def test_model_record_failure_does_not_replace_success_or_failure(monkeypatch, caplog):
    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db"))
    monkeypatch.setenv("LANGSMITH_TRACING", "false")

    def fail(*args, **kwargs):
        raise ConnectionError(PRIVATE)

    monkeypatch.setattr(ai_runs, "write", fail)
    model = llm.OpenAIModel("DOCUMENT", retry_delays=())
    monkeypatch.setattr(model, "_call", lambda *_: '{"ok":true}')
    assert model.json("system", PRIVATE) == {"ok": True}
    monkeypatch.setattr(model, "_call", fail)
    with pytest.raises(llm.ModelError) as caught:
        model.json("system", PRIVATE)
    assert isinstance(caught.value.__cause__, ConnectionError)
    assert "ConnectionError" in caplog.text and PRIVATE not in caplog.text


def test_bad_usage_does_not_retry_a_completed_model(monkeypatch, caplog):
    class Response:
        choices = [SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))]

        @property
        def usage(self):
            raise TimeoutError(PRIVATE)

    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db"))
    write = Mock()
    monkeypatch.setattr(ai_runs, "write", write)
    model = llm.OpenAIModel("DOCUMENT", sleep=lambda _: None)
    send = Mock(return_value=Response())
    monkeypatch.setattr(model, "_call", send)
    assert model.json("system", PRIVATE) == {"ok": True}
    send.assert_called_once()
    write.assert_called_once()
    row = write.call_args.args[1]
    assert row["prompt"] == row["completion"] == 0 and row["outcome"] == "ok"
    assert PRIVATE not in str(row) + caplog.text


def test_api_level_applies_only_to_service_logs(monkeypatch, capsys, trace):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(root, "level", logging.WARNING)
    for name in ("yuchion", "agents", "app"):
        monkeypatch.setattr(logging.getLogger(name), "level", logging.NOTSET)
    for level in ("basic", "debug"):
        root.handlers.clear()
        monkeypatch.setattr(config, "settings", replace(config.settings, log_detail=level))
        request_id.configure_logging()
        logging.getLogger("httpx").info("URL?serviceKey=%s", PRIVATE)
        request_id.log.info("test-info")
        logging.getLogger("app.core.jobs").warning("test-warn error_type=RuntimeError")
        try:
            raise ValueError(PRIVATE)
        except ValueError:
            request_id.log.exception(PRIVATE)
        output = capsys.readouterr().out
        assert ("test-info" in output) == (level == "debug")
        assert "test-warn" in output and PRIVATE not in output
        assert "where=test_mt_base_logging.py:" in output and "trace_id=test-request" in output
        assert "error_type=ValueError" in output and len(output.splitlines()) == (3 if level == "debug" else 2)


def test_free_text_trace_is_not_logged(caplog):
    token = request_id.active_trace_id.set(PRIVATE + "\nsecond-line")
    try:
        assert public_sources.legacy_source(lambda: 1 / 0) is None
    finally:
        request_id.active_trace_id.reset(token)
    assert "ZeroDivisionError" in caplog.text and PRIVATE not in caplog.text and "second-line" not in caplog.text


def test_compose_limits_logs_and_passes_shared_settings():
    services = yaml.safe_load((Path(__file__).parents[2] / "compose.yaml").read_text())["services"]
    for service in services.values():
        assert service["logging"] == {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}
    for name in ("api", "worker", "beat"):
        env = services[name]["environment"]
        assert env["LOG_DETAIL"] == "${LOG_DETAIL:-basic}"
        assert env["AI_RUN_RETENTION_DAYS"] == "${AI_RUN_RETENTION_DAYS:-30}"
        assert env["ACCESS_LOG_RETENTION_DAYS"] == "${ACCESS_LOG_RETENTION_DAYS:-730}"
        assert PRIVATE not in str(env)
