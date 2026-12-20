"""실제 시작 CLI와 환경 경계에서 개인정보 반향을 막는다."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
MARKER = 'private-person-01012345678'


def run(args, **env):
    return subprocess.run([sys.executable, *args], cwd=ROOT,
        env={**os.environ, 'PYTHONPATH': 'apps/api:.', 'DATA_BACKEND': 'mock',
             'APP_ENV': 'development', **env}, capture_output=True, text=True, timeout=40)


@pytest.mark.parametrize('name', ['DAILY_NOTE_WRITER_TIMEOUT', 'JWT_REFRESH_TTL_DAYS',
    'JWT_ACCESS_TTL_HOURS', 'MOCK_STREAM_DELAY_MS', 'HOLIDAYS', 'WORK_HOURS'])
def test_celery_import_error_does_not_echo_setting_input(name):
    result = run(['-m', 'celery', '-A', 'app.worker:celery_app', 'report'], **{name: MARKER})
    assert result.returncode != 0
    assert MARKER not in result.stdout + result.stderr
    assert name in result.stderr


@pytest.mark.parametrize('module', ['withdraw_child', 'purge_withdrawn', 'purge_org'])
def test_uuid_cli_error_is_fixed_before_any_db_access(module):
    result = run(['-m', 'app.maintenance.' + module, MARKER])
    assert result.returncode == 2
    assert MARKER not in result.stdout + result.stderr
    assert 'UUID 형식이 필요해요.' in result.stderr


@pytest.mark.parametrize('server', [False, True])
def test_worker_container_config_contains_only_runtime_credentials(server):
    args = ['docker', 'compose', '--env-file', '/dev/null', '-f', 'compose.yaml']
    if server:
        args += ['-f', 'infra/team-server/compose.server.yaml']
    result = subprocess.run(args + ['--profile', 'worker', 'config', '--format', 'json'], cwd=ROOT,
        env={**os.environ, 'JWT_SECRET': 'test-only-' * 5, 'CORS_ORIGINS': 'http://localhost',
             'POSTGRES_PASSWORD': 'test-only', 'VITE_API_BASE_URL': 'http://localhost',
             'DB_APP_URL': 'app-url', 'DB_BUS_URL': 'bus-url',
             **{name: MARKER for name in ['DB_BOOTSTRAP_URL', 'DB_MIGRATION_URL',
                'DB_APP_PASSWORD', 'DB_BUS_PASSWORD', 'DB_MIGRATION_PASSWORD',
                'DB_BACKUP_PASSWORD', 'DB_SUPPORT_PASSWORD', 'DATABASE_URL']}},
        capture_output=True, text=True, check=True)
    env = json.loads(result.stdout)['services']['worker']['environment']
    assert env['DB_APP_URL'] == 'app-url' and env['DB_BUS_URL'] == 'bus-url'
    assert MARKER not in json.dumps(env)
    assert not any((name.startswith('DB_') and name.endswith('_PASSWORD')) or name in {'DB_MIGRATION_URL', 'DB_BOOTSTRAP_URL'} for name in env)


def test_production_disables_llm_direct_trace_and_graph_error_metadata():
    result = run(['-c', '''
from agents.tracing_privacy import protect_tracing
assert not protect_tracing()
from agents import llm
from langsmith import Client, traceable, utils
from langgraph.graph import StateGraph
from typing import TypedDict
calls = []
Client.create_run = lambda *a, **k: calls.append(k)
Client.update_run = lambda *a, **k: calls.append(k)
assert not llm.tracing_on() and not utils.tracing_is_enabled()
client = object()
assert llm.traced(client, 'role', 'model') is client
@traceable
def fail(value):
    raise ValueError(value)
class State(TypedDict):
    value: str
builder = StateGraph(State)
builder.add_node('fail', lambda state: fail(state['value']))
builder.set_entry_point('fail')
graph = builder.compile()
try:
    graph.invoke({'value': 'private-person-01012345678'}, config={'metadata': {'secret': 'private-person-01012345678'}})
except ValueError:
    pass
else:
    raise AssertionError('error expected')
assert not calls
'''], APP_ENV='production', LANGSMITH_TRACING='true', LANGCHAIN_TRACING_V2='true',
        LANGSMITH_API_KEY='test-only-key', LANGSMITH_HIDE_INPUTS='true', LANGSMITH_HIDE_OUTPUTS='true')
    assert result.returncode == 0, result.stderr
    assert MARKER not in result.stderr
    assert result.stderr.count('PII_TRACING_DISABLED') == 1


def test_restore_psql_stderr_is_fixed_and_status_is_preserved():
    source = (ROOT / 'infra/backup/restore.sh').read_text()
    helper = source[source.index('restore_db_sh()'):source.index('restore_data()')]
    result = subprocess.run(['bash', '-c', 'db_sh() { echo "private-person-01012345678" >&2; return 37; };\n'
        + helper + '\nrestore_db_sh ignored'], capture_output=True, text=True)
    assert result.returncode == 37
    assert MARKER not in result.stdout + result.stderr
    assert 'DB 복원에 실패했어요.' in result.stderr


@pytest.mark.parametrize('separated', [False, True])
def test_api_exec_removes_admin_url_only_with_runtime_role_urls(tmp_path, separated):
    python = tmp_path / 'python'
    python.write_text('#!/bin/sh\nexit 0\n')
    python.chmod(0o755)
    env = {**os.environ, 'PATH': str(tmp_path) + ':' + os.environ['PATH'],
        'DATA_BACKEND': 'mock', 'DATABASE_URL': MARKER, 'DB_APP_URL': 'app' if separated else '',
        'DB_MIGRATION_URL': MARKER, 'DB_BOOTSTRAP_URL': MARKER, 'DB_BACKUP_PASSWORD': MARKER}
    result = subprocess.run(['bash', 'apps/api/entrypoint.sh', sys.executable, '-c',
        "import os; assert not any(os.getenv(k) for k in ('DB_MIGRATION_URL','DB_BOOTSTRAP_URL','DB_BACKUP_PASSWORD')); "
        + ("assert 'DATABASE_URL' not in os.environ" if separated else "assert os.environ['DATABASE_URL'] == 'private-person-01012345678'")],
        cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
