"""역할 주소 선택·기동 자격 수명·스케줄러의 최소 환경을 확인한다."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from app.core import db

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def clean_role_settings(monkeypatch):
    for role in db.ROLES:
        monkeypatch.delenv(f"DB_{role.upper()}_URL", raising=False)
    for name in ("APP_ENV", "DB_PROCESS_ROLE", "DB_BOOTSTRAP_URL"):
        monkeypatch.delenv(name, raising=False)


def test_legacy_local_url_and_distinct_role_urls(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://local:local@localhost/local")
    assert db.database_url().username == "local"
    monkeypatch.setenv("DB_APP_URL", "postgresql://yuchion_app:secret@db/app")
    assert db.database_url().username == "yuchion_app"
    with pytest.raises(ValueError, match="DB_BUS_URL"):
        db.database_url("bus")
    monkeypatch.setenv("DB_BUS_URL", "postgresql://yuchion_bus:secret@db/app")
    assert db.database_url("bus").username == "yuchion_bus"
    monkeypatch.setenv("DB_BUS_URL", "postgresql://yuchion_app:secret@db/app")
    with pytest.raises(ValueError, match="yuchion_bus"):
        db.database_url("bus")


def test_production_never_falls_back_to_common_admin(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://admin:secret@db/app")
    with pytest.raises(ValueError, match="DB_APP_URL"):
        db.database_url()
    monkeypatch.setenv("DB_APP_URL", "postgresql://admin:secret@db/app")
    with pytest.raises(ValueError, match="yuchion_app"):
        db.database_url()


def test_migration_process_selects_dedicated_credentials(monkeypatch):
    monkeypatch.setenv("DB_APP_URL", "postgresql://yuchion_app:secret@db/app")
    monkeypatch.setenv("DB_MIGRATION_URL", "postgresql://yuchion_migration:secret@db/app")
    monkeypatch.setenv("DB_PROCESS_ROLE", "migration")
    assert db.database_url().username == "yuchion_migration"
    admin = "postgresql://admin:secret@db/app"
    monkeypatch.setenv("DB_BOOTSTRAP_URL", admin)
    monkeypatch.setenv("DB_MIGRATION_URL", admin)
    assert db.database_url("migration").username == "admin"


def test_entrypoint_scopes_migration_secrets_to_children(tmp_path):
    log = tmp_path / "calls"
    python = tmp_path / "python"
    python.write_text('''#!/usr/bin/env bash
echo "$*|${DB_PROCESS_ROLE:-}|${DB_MIGRATION_URL:-}" >> "$CALL_LOG"
''')
    server = tmp_path / "server"
    server.write_text('''#!/usr/bin/env bash
[[ -z "${DB_PROCESS_ROLE:-}${DB_MIGRATION_URL:-}${DB_BOOTSTRAP_URL:-}${DB_APP_PASSWORD:-}${DB_BUS_PASSWORD:-}${DB_SUPPORT_PASSWORD:-}" ]] || exit 43
[[ "$DB_APP_URL" == app && "$DB_BUS_URL" == bus ]] || exit 44
echo server >> "$CALL_LOG"
''')
    python.chmod(0o755)
    server.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", DATA_BACKEND="db", SEED_DEMO="false",
        DB_APP_URL="app", DB_BUS_URL="bus", DB_MIGRATION_URL="migration", DB_BOOTSTRAP_URL="bootstrap",
        DB_APP_PASSWORD="secret", DB_BUS_PASSWORD="secret", DB_SUPPORT_PASSWORD="secret", CALL_LOG=str(log))
    subprocess.run(["bash", "apps/api/entrypoint.sh", str(server)], cwd=ROOT, env=env, check=True, capture_output=True)
    calls = log.read_text().splitlines()
    assert "alembic" in calls[1] and calls[1].endswith("||bootstrap")
    assert "db_prepare|migration|migration" in calls[2]
    assert calls[-1] == "server"


def test_beat_import_and_schedule_load_with_only_compose_environment():
    result = subprocess.run(["docker", "compose", "--env-file", "/dev/null", "--profile", "worker",
                             "config", "--format", "json"], cwd=ROOT,
        env={**os.environ, "DATA_BACKEND": "db", "RUN_IN": "worker",
             "CELERY_BROKER_URL": "redis://broker.invalid:6379/0"},
        check=True, capture_output=True, text=True)
    env = json.loads(result.stdout)["services"]["beat"]["environment"]
    env["PYTHONPATH"] = str(ROOT / "apps/api")
    result = subprocess.run([sys.executable, "-c", "from app import worker; from celery.beat import Scheduler; "
        "assert not worker.enabled(); assert worker.bus_auto_end() == 0; "
        "headers = {}; worker.stamp('yuchion.sweep', headers); assert headers['published_at'] > 0; "
        "scheduler = Scheduler(worker.celery_app, lazy=True); scheduler.setup_schedule(); "
        "assert {entry.task for entry in scheduler.schedule.values()} == {"
        "'yuchion.sweep', 'yuchion.deliver_notifications', 'yuchion.consultation_reminders', "
        "'yuchion.expire_requests', 'yuchion.bus_auto_end'}; "
        "assert not {'app.core.db', 'app.core.config', 'app.core.field_crypto'} & __import__('sys').modules.keys(); "
        "print('[TEST] beat=PASS scheduled_tasks=5')"],
        cwd=ROOT, env=env, check=True, capture_output=True, text=True, timeout=30)
    assert "beat=PASS scheduled_tasks=5" in result.stdout


def test_compose_separates_api_bootstrap_worker_and_beat_credentials():
    env = {**os.environ, "DB_APP_URL": "app", "DB_BUS_URL": "bus", "DB_MIGRATION_URL": "migration",
           "DB_BOOTSTRAP_URL": "bootstrap", "DB_APP_PASSWORD": "secret"}
    result = subprocess.run(["docker", "compose", "--env-file", "/dev/null", "--profile", "worker",
                             "config", "--format", "json"], cwd=ROOT, env=env,
                            check=True, capture_output=True, text=True)
    services = json.loads(result.stdout)["services"]
    api, worker, beat = (services[name]["environment"] for name in ("api", "worker", "beat"))
    assert api["DB_BOOTSTRAP_URL"] == "bootstrap"
    assert worker["DB_APP_URL"] == "app" and worker["DB_BUS_URL"] == "bus"
    assert not any(worker.get(key) for key in ("DB_MIGRATION_URL", "DB_BOOTSTRAP_URL", "DB_APP_PASSWORD", "DB_BACKUP_PASSWORD", "DB_SUPPORT_PASSWORD"))
    beat_keys = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]["beat"]["environment"].keys()
    assert set(beat) == set(beat_keys)


def test_worker_drops_bootstrap_credentials_on_initialization(monkeypatch):
    from app.worker import discard_bootstrap_credentials
    names = ("DB_MIGRATION_URL", "DB_BOOTSTRAP_URL", "DB_APP_PASSWORD", "DB_BUS_PASSWORD",
             "DB_MIGRATION_PASSWORD", "DB_BACKUP_PASSWORD", "DB_SUPPORT_PASSWORD", "DB_BACKUP_URL", "DB_SUPPORT_URL")
    for name in names:
        monkeypatch.setenv(name, "[TEST] startup-only")
    monkeypatch.setenv("DB_APP_URL", "app")
    monkeypatch.setenv("DB_BUS_URL", "bus")
    discard_bootstrap_credentials()
    assert not any(os.getenv(name) for name in names)
    assert os.environ["DB_APP_URL"] == "app" and os.environ["DB_BUS_URL"] == "bus"


@pytest.mark.parametrize("production", [False, True])
@pytest.mark.parametrize("role", ["migration", "backup", "support"])
def test_empty_admin_urls_are_absent_and_do_not_reuse_runtime_credentials(monkeypatch, production, role):
    monkeypatch.setenv("APP_ENV", "production" if production else "development")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DB_APP_URL", "postgresql://yuchion_app:test-only@db/app")
    monkeypatch.setenv("DB_BUS_URL", "postgresql://yuchion_bus:test-only@db/app")
    monkeypatch.setenv("DB_BOOTSTRAP_URL", "")
    monkeypatch.setenv(f"DB_{role.upper()}_URL", "")
    assert db.database_url().username == "yuchion_app"
    assert db.database_url("bus").username == "yuchion_bus"
    with pytest.raises(ValueError, match=f"DB_{role.upper()}_URL"):
        db.database_url(role)
