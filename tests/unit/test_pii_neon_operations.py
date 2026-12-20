"""설정·추적·운영 출력의 개인정보 경계를 확인한다."""
import io
import json
import logging
import os
from contextlib import contextmanager
from datetime import date
from unittest.mock import patch

import pytest

from app.core import config, db, log_redact
from app.core.startup_errors import StartupConfigurationError


@pytest.mark.parametrize('role', ['app', 'bus', 'migration', 'backup', 'support'])
def test_empty_role_password_is_rejected(role, monkeypatch):
    monkeypatch.setenv('APP_ENV', 'production')
    monkeypatch.setenv(f'DB_{role.upper()}_URL', f'postgresql://yuchion_{role}:@db/test')
    with pytest.raises(ValueError, match='비밀번호'):
        db.database_url(role)


def test_migration_engine_needs_no_app_url(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'production')
    monkeypatch.delenv('DB_APP_URL', raising=False)
    monkeypatch.setenv('DB_MIGRATION_URL', 'postgresql://yuchion_migration:test@db/test')
    engine = db.role_engine.__wrapped__('migration')
    try:
        assert engine.url.username == 'yuchion_migration'
    finally:
        engine.dispose()


@pytest.mark.parametrize('name', ['HOLIDAYS', 'JWT_ACCESS_TTL_HOURS', 'DAILY_NOTE_WRITER_TIMEOUT'])
def test_conversion_errors_preserve_only_setting_name(name, monkeypatch):
    monkeypatch.setenv(name, 'private-marker')
    with pytest.raises(StartupConfigurationError) as error:
        config.load_settings()
    assert name in str(error.value) and 'private-marker' not in str(error.value)


def test_formatter_and_logger_name_survive_without_ambient_exception():
    handler = logging.StreamHandler(io.StringIO())
    formatter = logging.Formatter('%(asctime)s %(name)s %(message)s')
    handler.setFormatter(formatter)
    log_redact._protect_handler(handler)
    assert handler.formatter is formatter
    try:
        raise ValueError('private-marker')
    except ValueError:
        record = logging.LogRecord('app.worker', 20, __file__, 1, 'ordinary', (), None)
        log_redact.privacy_filter.filter(record)
    assert record.name == 'app.worker'
    assert 'error_type=None' in record.getMessage()
    assert 'private-marker' not in formatter.format(record)


def test_all_percent_formats_and_logger_log_use_literal_source(tmp_path, monkeypatch):
    folder = tmp_path / 'apps'
    folder.mkdir()
    source = folder / 'sample.py'
    source.write_text('logger.log(20, "count=%d repr=%r float=%.2f key=%(key)s", 1)\n')
    monkeypatch.setattr(log_redact, '_root', tmp_path)
    record = logging.LogRecord('app', 20, str(source), 1,
        'count=%d repr=%r float=%.2f key=%(key)s', ('private-marker',), None)
    log_redact.privacy_filter.filter(record)
    assert record.getMessage().count('[redacted]') == 5
    assert 'private-marker' not in record.getMessage()


@pytest.mark.parametrize('key', ['', '   ', 'test-only'])
def test_production_scrubs_all_destinations_even_when_opted_in(key, monkeypatch):
    from agents import tracing_privacy
    monkeypatch.setenv('APP_ENV', 'production')
    monkeypatch.setenv('LANGSMITH_PRODUCTION_TRACING', 'on')
    monkeypatch.setenv('LANGSMITH_API_KEY', key)
    for prefix in ('LANGSMITH', 'LANGCHAIN'):
        for field in ('ENDPOINT', 'RUNS_ENDPOINTS', 'PROFILE', 'CONFIG_FILE'):
            monkeypatch.setenv(prefix + '_' + field, 'private-marker')
    assert tracing_privacy.protect_tracing() is bool(key.strip())
    for prefix in ('LANGSMITH', 'LANGCHAIN'):
        for field in ('ENDPOINT', 'RUNS_ENDPOINTS', 'PROFILE', 'CONFIG_FILE'):
            assert prefix + '_' + field not in os.environ
    from langsmith import run_trees
    if key.strip():
        assert run_trees.get_cached_client().api_url == 'https://api.smith.langchain.com'


def test_cli_previews_keep_counts_without_identifiers(monkeypatch, capsys):
    from app.maintenance import purge_org, withdraw_child, media_sweep, purge_withdrawn
    from uuid import uuid4
    marker = str(uuid4())
    monkeypatch.setattr(purge_org, 'purge', lambda *a: {'org_id': marker, 'counts': {'children': 4}, 'files': 7, 'at': '2026-12-20T00:00:00Z'})
    purge_org.main([marker])
    assert json.loads(capsys.readouterr().out) == {'targets': 1, 'counts': {'children': 4}, 'files': 7, 'at': '2026-12-20T00:00:00Z'}
    todo = dict(child_id=marker, org_id=marker, guardian_ids=[marker], face_count=2, solo_photos=[{'id':marker}],
                memory_ids=[marker], growth_video_ids=[marker], profile_photo=marker, withdrawn_at=None)
    monkeypatch.setattr(withdraw_child, 'withdraw', lambda *a: todo)
    withdraw_child.main([marker])
    output = capsys.readouterr().out
    assert marker not in output and json.loads(output.splitlines()[0])['files'] == 3
    monkeypatch.setattr(media_sweep, 'sweep', lambda *a: [marker]*50)
    media_sweep.main([])
    assert capsys.readouterr().out.splitlines() == ['고아 파일 50개 (지우려면 --apply)']
    @contextmanager
    def transaction():
        class Connection:
            def scalar(self, *args): return 3
        yield Connection()
    monkeypatch.setattr(purge_withdrawn, 'transaction', transaction)
    monkeypatch.setattr(purge_withdrawn, 'due', lambda *a: [marker])
    monkeypatch.setattr(purge_withdrawn, 'targets', lambda *a: {'org': marker})
    monkeypatch.setattr(purge_withdrawn, 'plan', lambda *a: {'children': 1})
    purge_withdrawn.main([])
    output = capsys.readouterr().out
    assert marker not in output and json.loads(output)['targets'] == 1


def test_recovery_tables_keep_operational_values(monkeypatch, capsys):
    from tools import daily_note_recovery as tool
    marker = 'private-marker'
    incident = dict.fromkeys(tool.COLUMNS, 10)
    incident.update(incident_id=marker, recovery_status='recovered', trigger='auto_retry')
    child = dict(input_id=marker, child_id=marker, trigger='auto_retry', recovery_status='recovered',
                 failed_at='2026-12-20T01:00:00+09:00', recovered_at=None, duration_ms=123)
    result = dict(incidents=[incident], recovery_rate=1, detection_ms=None, duration_ms=None,
                  recovered=1, fallback=0, handed_off=0, pending=0, handed_children=0, by_strategy={},
                  child_recovery=dict(children=[child], targets=1, recovered=1, handed_off=0, unmeasurable=0,
                                      automatic_targets=1, automatic_recovery_rate=1, duration_ms=123))
    monkeypatch.setattr(tool, 'summarize', lambda *a: result)
    from contextlib import nullcontext
    monkeypatch.setattr(tool, 'create_engine', lambda *a, **k: type('Engine', (), {'connect': lambda self: nullcontext(None)})())
    with patch('sys.argv', ['tool', '--db-url', 'unused', '--since', date.today().isoformat()]):
        tool.main()
    output = capsys.readouterr().out
    assert marker not in output and 'auto_retry' in output and '123' in output and child['failed_at'] in output


@pytest.mark.parametrize('client_id', [None, 'private-marker'])
def test_http_server_trace_matches_response_when_server_generated(client_id):
    import asyncio
    from fastapi import Request
    from starlette.responses import Response
    from app.core import request_id
    from uuid import UUID
    observed = []
    request = Request({'type': 'http', 'method': 'GET', 'path': '/',
                       'headers': [] if client_id is None else [(b'x-request-id', client_id.encode())]})
    async def call_next(request):
        observed.append(log_redact.server_trace_id.get())
        return Response()
    response = asyncio.run(request_id.request_id_middleware(request, call_next))
    assert isinstance(observed[0], UUID)
    if client_id is None:
        assert str(observed[0]) == response.headers['X-Request-ID']
    else:
        assert response.headers['X-Request-ID'] == client_id and str(observed[0]) != client_id


def test_local_environment_template_keeps_single_url_and_server_db_default():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    local = (root/'.env.example').read_text().splitlines()
    assert not any(line.startswith('DB_') and '_URL=' in line for line in local)
    for filename in ('.env.example', 'infra/team-server/.env.server.example'):
        lines = (root/filename).read_text().splitlines()
        assert 'LANGSMITH_PRODUCTION_TRACING=off' in lines
        assert not any(line.startswith('LANGSMITH_PRODUCTION_TRACING=') and '#' in line for line in lines)
        assert all('${POSTGRES_DB:-yuchion}' in line for line in lines if '@db:5432/${POSTGRES_DB' in line)


def test_error_record_carries_type_without_plaintext_even_before_filter(monkeypatch):
    from app.core import jobs
    records = []
    monkeypatch.setattr(jobs.log, 'error', lambda msg, *args, **kwargs: records.append((msg, args, kwargs)))
    def fail():
        raise RuntimeError('private-marker')
    jobs.isolated_step('known_step', fail)
    msg, args, kwargs = records[0]
    assert kwargs['exc_info'] == (RuntimeError, None, None)
    record = logging.LogRecord('standalone', 40, __file__, 1, msg, args, kwargs['exc_info'])
    assert 'private-marker' not in logging.Formatter('%(message)s').format(record)


def test_restore_bootstrap_preflight_fails_before_stopping_or_dropping(tmp_path):
    from test_backup_scripts import backup_folder, run
    folder = backup_folder(tmp_path/'backup')
    result, calls = run(tmp_path, 'restore.sh', folder, tmp_path/'server.env', '--yes',
                        fail='app.maintenance.bootstrap_roles --check', SKIP_EXPORT='1')
    assert result.returncode == 42
    assert 'DROP DATABASE' not in calls and ' stop ' not in calls


@pytest.mark.parametrize('name', ['DB_BOOTSTRAP_URL', 'DB_SUPPORT_PASSWORD'])
def test_bootstrap_preflight_keeps_setting_diagnostic_without_values(name, monkeypatch):
    from app.maintenance import bootstrap_roles
    monkeypatch.setenv('DB_BOOTSTRAP_URL', 'private-marker')
    monkeypatch.delenv(name, raising=False)
    with pytest.raises(StartupConfigurationError) as error:
        bootstrap_roles.main()
    assert name in str(error.value) and 'private-marker' not in str(error.value)
