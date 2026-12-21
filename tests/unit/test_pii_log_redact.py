"""모든 로깅 경로의 실제 출력과 추적 차단을 합성 자료로 검사한다."""

import io
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID, uuid4

import pytest

from app.core.log_redact import install_log_redaction, redact_for_log, server_trace_id

ROOT = Path(__file__).resolve().parents[2]
MARKER = "평문검사-홍길동-010-0000-4321"


@pytest.mark.parametrize("name", ["yuchion.api", "agents.graphs.daily_note", "uvicorn.access",
                                    "celery.app.trace", "tools.mcp.server", "sqlalchemy.engine"])
def test_existing_and_future_handlers_drop_all_private_record_fields(name):
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    logger = logging.getLogger(name)
    logger.addHandler(handler)
    token = server_trace_id.set(uuid4())
    try:
        try:
            raise ValueError(MARKER)
        except ValueError:
            logger.error("%s child_id=%s path=%s", MARKER, MARKER, f"/media/{MARKER}.jpg",
                         exc_info=True, stack_info=True, extra={"private": {MARKER: MARKER},
                         "trace_id": MARKER})
        text = output.getvalue()
        assert MARKER not in text and "/media/" not in text and "Traceback" not in text
        assert "ValueError" in text and str(server_trace_id.get()) in text
        # JSON 로거도 extra/인자/traceback을 꺼낼 수 없다.
        record = logger.makeRecord(name, logging.ERROR, MARKER, 1, MARKER, (), None,
                                   extra={"private": MARKER})
        record.exc_text = MARKER
        handler.filter(record)
        assert MARKER not in json.dumps(record.__dict__, ensure_ascii=False)
    finally:
        server_trace_id.reset(token)
        logger.removeHandler(handler)


def test_redaction_never_formats_or_stringifies_input():
    class Private:
        def __str__(self):
            raise AssertionError("원문을 평가하면 안 돼요")

    text = redact_for_log(Private(), trace_id=MARKER)
    assert MARKER not in text
    UUID(text.split("trace_id=")[1])


def test_reinstallation_and_multiple_handlers_keep_server_trace_and_error_type():
    logger = logging.getLogger("privacy-test")
    outputs = [io.StringIO(), io.StringIO()]
    handlers = [logging.StreamHandler(output) for output in outputs]
    for handler in handlers:
        logger.addHandler(handler)
    try:
        install_log_redaction()
        install_log_redaction()
        try:
            raise RuntimeError(MARKER)
        except RuntimeError:
            logger.exception(MARKER)
        assert outputs[0].getvalue() == outputs[1].getvalue()
        assert "RuntimeError" in outputs[0].getvalue() and MARKER not in outputs[0].getvalue()
    finally:
        for handler in handlers:
            logger.removeHandler(handler)


def run_python(code, **environment):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LANGSMITH_", "LANGCHAIN_"))}
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                          env={**env, "PYTHONPATH": "apps/api:.", **environment},
                          text=True, capture_output=True, timeout=45)


@pytest.mark.parametrize("setting", ["LANGSMITH_HIDE_INPUTS", "LANGCHAIN_HIDE_OUTPUTS",
    "LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT", "LANGSMITH_RUNS_ENDPOINTS",
    "LANGCHAIN_RUNS_ENDPOINTS", "LANGSMITH_PROFILE", "LANGSMITH_CONFIG_FILE"])
def test_unsafe_production_tracing_is_disabled_for_aliases_and_direct_sdk(setting):
    code = '''
import app
from agents.tracing_privacy import protect_tracing
from langsmith import utils
from langsmith.run_helpers import traceable
import os
assert not utils.tracing_is_enabled()
assert not protect_tracing()
for prefix in ('LANGSMITH', 'LANGCHAIN'):
    assert os.environ[prefix + '_TRACING'] == 'false'
    assert os.environ[prefix + '_TRACING_V2'] == 'false'
@traceable
def work(value):
    return value
assert work('private') == 'private'
print('[TEST] disabled=PASS')
'''
    result = run_python(code, APP_ENV="production", LANGSMITH_TRACING="true",
                        LANGSMITH_API_KEY="test-only-key", **{setting: MARKER})
    assert result.returncode == 0, result.stderr
    assert MARKER not in result.stderr
    assert result.stderr.count("PII_TRACING_DISABLED") == 1
    assert "disabled=PASS" in result.stdout


def test_production_tracing_stays_off_even_with_input_output_hiding():
    result = run_python("import app; from langsmith import utils; assert not utils.tracing_is_enabled()",
        APP_ENV="prod", LANGSMITH_TRACING="true", LANGSMITH_API_KEY="test-only-key",
        LANGSMITH_HIDE_INPUTS="true", LANGSMITH_HIDE_OUTPUTS="true")
    assert result.returncode == 0, result.stderr
    assert result.stderr.count("PII_TRACING_DISABLED") == 1


def test_cached_client_and_cached_environment_cannot_bypass_guard():
    result = run_python('''
from langsmith import utils, run_trees
import os
utils.get_env_var('TRACING', default='')
run_trees._CLIENT = object()
os.environ['APP_ENV'] = 'production'
import app
assert not utils.tracing_is_enabled()
assert utils.get_env_var('TRACING') == 'false'
''', LANGSMITH_TRACING="true", LANGSMITH_API_KEY="test-only-key")
    assert result.returncode == 0, result.stderr
    assert result.stderr.count("PII_TRACING_DISABLED") == 1


def test_uncaught_exceptions_do_not_print_private_traceback():
    result = run_python(f"import app; raise ValueError({MARKER!r})")
    assert result.returncode != 0
    assert MARKER not in result.stderr and "Traceback" not in result.stderr
    assert "ValueError" in result.stderr


def test_worker_tasks_get_fresh_server_traces_and_reset_nested_contexts():
    from app.worker import start_task_trace, end_task_trace

    initial = server_trace_id.get()
    start_task_trace()
    first = server_trace_id.get()
    start_task_trace()
    second = server_trace_id.get()
    assert isinstance(first, UUID) and isinstance(second, UUID) and first != second
    end_task_trace()
    assert server_trace_id.get() == first
    end_task_trace()
    assert server_trace_id.get() == initial


def test_standalone_agents_can_import_without_api_pythonpath():
    result = subprocess.run([sys.executable, "-c", "from agents import llm; assert not llm.tracing_on()"],
                            cwd=ROOT, env={"PATH": os.environ["PATH"], "APP_ENV": "development"},
                            capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr


def test_first_party_logging_messages_and_startup_diagnostics_are_literal():
    import ast

    failures = []
    for folder in ("apps", "agents", "tools"):
        for path in (ROOT / folder).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            logger_names = {"log", "logger", "logging"}
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute):
                    if node.value.func.attr == "getLogger":
                        logger_names.update(t.id for t in node.targets if isinstance(t, ast.Name))
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                function = node.func
                startup = isinstance(function, ast.Name) and function.id == "StartupConfigurationError"
                logging_call = (isinstance(function, ast.Attribute)
                                and function.attr in {"debug", "info", "warning", "error", "exception", "critical", "fatal", "warn", "log"}
                                and (isinstance(function.value, ast.Name) and function.value.id in logger_names
                                     or isinstance(function.value, ast.Call) and isinstance(function.value.func, ast.Attribute)
                                     and function.value.func.attr == "getLogger"))
                setting_call = isinstance(function, ast.Name) and function.id == "_setting_value"
                if setting_call:
                    assert len(node.args) == 4 and isinstance(node.args[3], ast.Constant)
                if startup and isinstance(node.args[0], ast.Name) and node.args[0].id == "error_message":
                    assert path == ROOT / "apps/api/app/core/config.py"
                    helper = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_setting_value")
                    assert node in list(ast.walk(helper))
                    continue
                if not (startup or logging_call):
                    continue
                message = node.args[1] if logging_call and function.attr == "log" else node.args[0]
                if not (isinstance(message, ast.Constant) and type(message.value) is str):
                    failures.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not failures, failures


def test_fixed_operational_messages_survive_but_args_and_unknown_extra_do_not(monkeypatch, caplog):
    from app.core import jobs
    from app.core.errors import ApiError
    from app import worker

    def fail():
        raise RuntimeError(MARKER)

    jobs.isolated_step("unread_care", fail)
    assert "주기 점검 단계 실패" in caplog.text and "unread_care" in caplog.text
    assert "RuntimeError" in caplog.text and MARKER not in caplog.text
    caplog.clear()
    jobs.isolated_step(MARKER, fail)
    assert MARKER not in caplog.text
    with pytest.raises(ApiError):
        try:
            raise ApiError(401, "UNAUTHENTICATED", MARKER, private=MARKER)
        except ApiError:
            logging.getLogger("privacy").exception("%s", MARKER, extra={"code": MARKER})
            raise
    assert "code=UNAUTHENTICATED" in caplog.text and MARKER not in caplog.text
    monkeypatch.setattr(worker, "settings", type("Config", (), {"data_backend": "mock", "run_in": "api"})())
    worker.warn_disabled_worker()
    assert "워커 작업 비활성" in caplog.text


def test_rehearsal_failure_has_no_response_body_or_path():
    import httpx
    from tools.rehearse_daily_note import Failed, rehearse

    def respond(request):
        return httpx.Response(500, text=MARKER)

    with httpx.Client(base_url="http://testserver", transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(Failed) as error:
            rehearse(client, MARKER, MARKER, MARKER)
    assert MARKER not in str(error.value) and "/auth/" not in str(error.value)
    assert "HTTP 500" in str(error.value)


def test_all_standalone_sqlalchemy_engines_hide_parameters():
    import ast

    for filename in ("tools/eval_compare/env.py", "tools/daily_note_recovery.py", "apps/api/app/core/db.py"):
        calls = [node for node in ast.walk(ast.parse((ROOT / filename).read_text()))
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "create_engine"]
        assert calls
        for call in calls:
            assert any(item.arg == "hide_parameters" and isinstance(item.value, ast.Constant)
                       and item.value.value is True for item in call.keywords), filename


def test_flat_container_layout_keeps_fixed_messages(tmp_path):
    import shutil

    for source, target in ((ROOT / "apps/api/app", tmp_path / "app"), (ROOT / "agents", tmp_path / "agents")):
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
    result = subprocess.run([sys.executable, "-c", '''
from app.core.jobs import isolated_step

def fail():
    raise RuntimeError('private-marker')

isolated_step('unread_care', fail)
'''], cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(tmp_path)}, capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr
    assert "주기 점검 단계 실패" in result.stderr and "unread_care" in result.stderr
    assert "RuntimeError" in result.stderr and "private-marker" not in result.stderr


@pytest.mark.parametrize("code", ["UNAUTHENTICATED", "INVITE_EXPIRED", MARKER])
def test_api_error_codes_survive_without_free_message_or_details(code, caplog):
    from app.core.errors import ApiError

    try:
        raise ApiError(400, code, MARKER, detail=MARKER)
    except ApiError:
        logging.getLogger("privacy").exception("%s", MARKER)
    assert MARKER not in caplog.text
    if code != MARKER:
        assert "code=" + code in caplog.text


def test_service_formatter_cannot_append_client_trace_after_redaction():
    from app.core import request_id

    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(request_id._ServiceFormatter("%(levelname)s %(name)s %(message)s"))
    request_id.log.addHandler(handler)
    # ASCII 입력도 클라이언트가 정한 값이므로 로그에 다시 붙이면 안 된다.
    client = "private-client-trace-01000004321"
    api_token = request_id.active_trace_id.set(client)
    server_token = server_trace_id.set(uuid4())
    try:
        try:
            raise ValueError(MARKER)
        except ValueError as error:
            where = request_id.log_failure(error)
        result = output.getvalue()
        assert "ValueError" in result and str(server_trace_id.get()) in result
        assert MARKER not in result and client not in result and where not in result
    finally:
        server_trace_id.reset(server_token)
        request_id.active_trace_id.reset(api_token)
        request_id.log.removeHandler(handler)


@pytest.mark.parametrize("name", ["AI_RUN_RETENTION_DAYS", "ACCESS_LOG_RETENTION_DAYS"])
def test_new_retention_setting_error_does_not_echo_input(monkeypatch, name):
    from app.core.config import load_settings
    from app.core.startup_errors import StartupConfigurationError

    monkeypatch.setenv(name, MARKER)
    with pytest.raises(StartupConfigurationError) as caught:
        load_settings()
    assert name in str(caught.value) and MARKER not in str(caught.value)


def test_access_record_failure_restores_request_and_log_context(monkeypatch):
    import asyncio
    from dataclasses import replace
    from types import SimpleNamespace

    from app.core import access_log, request_id

    original = (request_id.active_trace_id.get(), server_trace_id.get(), access_log.pending.get())
    monkeypatch.setattr(request_id, "settings", replace(request_id.settings, data_backend="db"))

    async def respond(request):
        assert request_id.active_trace_id.get() == request.state.trace_id
        assert isinstance(server_trace_id.get(), UUID)
        return SimpleNamespace(status_code=200, headers={})

    async def fail(*args):
        raise RuntimeError(MARKER)

    monkeypatch.setattr(request_id, "run_in_threadpool", fail)
    request = SimpleNamespace(headers={"X-Request-ID": MARKER}, state=SimpleNamespace())
    async def check():
        with pytest.raises(RuntimeError):
            await request_id.request_id_middleware(request, respond)
        assert (request_id.active_trace_id.get(), server_trace_id.get(), access_log.pending.get()) == original

    asyncio.run(check())



def test_key_configuration_error_keeps_setting_names_without_original_message(monkeypatch):
    from app.core import field_crypto
    from app.core.config import load_settings
    from app.core.startup_errors import StartupConfigurationError

    monkeypatch.setenv("DATA_BACKEND", "db")
    monkeypatch.setenv("JWT_SECRET", "[TEST]-startup-key-error-32-bytes-min")

    def fail():
        raise RuntimeError(MARKER)

    monkeypatch.setattr(field_crypto, "keyring", fail)
    with pytest.raises(StartupConfigurationError) as caught:
        load_settings()
    assert "PII_KEYS·PII_ACTIVE_KEY·PII_INDEX_KEY" in str(caught.value) and MARKER not in str(caught.value)
