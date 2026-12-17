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


def test_safe_production_tracing_sets_hiding_and_exact_destination():
    result = run_python('''
import app, os
from langsmith import utils
assert utils.tracing_is_enabled()
for prefix in ('LANGSMITH', 'LANGCHAIN'):
    assert os.environ[prefix + '_HIDE_INPUTS'] == 'true'
    assert os.environ[prefix + '_HIDE_OUTPUTS'] == 'true'
    assert os.environ[prefix + '_ENDPOINT'] == 'https://api.smith.langchain.com'
print('[TEST] safe=PASS')
''', APP_ENV="prod", LANGSMITH_TRACING="true", LANGSMITH_API_KEY="test-only-key")
    assert result.returncode == 0, result.stderr
    assert "PII_TRACING_DISABLED" not in result.stderr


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
