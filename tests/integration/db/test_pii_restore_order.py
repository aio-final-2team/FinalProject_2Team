"""중지 직전의 삭제 커밋을 복원 뒤 유지하고, 정지된 스냅샷에서 이력을 추출한다."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.pii_fields import pii_text
from app.maintenance import after_restore
from app.mock import seed
from test_pii_backup import DOCKER, ROOT


def test_inflight_deletion_commits_before_export_and_only_recorded_services_restart(seeded_db, tmp_path):
    url = make_url(os.environ["TEST_DATABASE_URL"])
    assert url.port != 5432 and (url.database or "").startswith("t_")
    docker = tmp_path / "bin/docker"
    docker.parent.mkdir()
    hook = '''
    if "stop" in args:
        from pathlib import Path
        import time
        Path(os.environ["STOP_MARKER"]).touch()
        deadline = time.monotonic() + 30
        while not Path(os.environ["COMMIT_MARKER"]).exists():
            if time.monotonic() > deadline:
                sys.exit(44)
            time.sleep(0.02)
    if "app.maintenance.after_restore" in args and "export" in args:
        assert os.path.exists(os.environ["COMMIT_MARKER"]), "export before writers stopped"
'''
    source = DOCKER.replace('    if "exec" in args:', hook + '\n    if "exec" in args:')
    source = source.replace('print("api\\nworker\\nbeat")', 'print("api\\nbeat")')
    docker.write_text(f"#!{sys.executable}\n" + source)
    docker.chmod(0o700)
    media = tmp_path / "media"
    media.mkdir()
    env_file = tmp_path / "server.env"
    env_file.write_text("# [TEST]\n")
    environment = {**os.environ, "PATH": f"{docker.parent}:{os.environ['PATH']}",
                   "PYTHONPATH": f"{ROOT / 'apps/api'}:{ROOT}", "CALL_LOG": str(tmp_path / "calls"),
                   "BACKUP_DIR": str(tmp_path / "backups"), "MEDIA_DIR": str(media),
                   "STOP_MARKER": str(tmp_path / "stopped"), "COMMIT_MARKER": str(tmp_path / "committed"),
                   "DB_BOOTSTRAP_URL": url.render_as_string(hide_password=False),
                   "DB_BACKUP_URL": url.set(drivername="postgresql", username="yuchion_backup",
                       password=os.environ["DB_BACKUP_PASSWORD"]).render_as_string(hide_password=False),
                   "POSTGRES_DB": url.database, "POSTGRES_USER": url.username,
                   "PGHOST": url.host, "PGPORT": str(url.port), "PGUSER": url.username,
                   "PGPASSWORD": url.password, "PGDATABASE": url.database}

    def run(script, *args):
        result = subprocess.run(["bash", str(ROOT / "infra/backup" / script), *map(str, args)],
                                env=environment, capture_output=True, text=True, timeout=180)
        assert result.returncode == 0, result.stdout + result.stderr

    with seeded_db.begin() as connection:
        post = connection.scalar(pii_text("""INSERT INTO feed_posts(org_id,lane,author_id,body,status)
            VALUES (:org,'org',:author,:body,'published') RETURNING id""", writes={'body': 'feed_posts.body'}, defaults={'body': '[TEST] pending deletion'}),
            {"org": seed.ORG, "author": seed.PARENT})
    run("backup.sh", env_file)
    folder, = Path(environment["BACKUP_DIR"]).iterdir()

    def delete_inflight():
        with seeded_db.begin() as connection:
            connection.execute(pii_text("UPDATE feed_posts SET deleted_at=now(),body=:body WHERE id=:id", writes={"body": "feed_posts.body"}, defaults={"body": "(지운 글)"}), {"id": post})
            deadline = time.monotonic() + 60
            while not Path(environment["STOP_MARKER"]).exists():
                assert time.monotonic() < deadline
                time.sleep(0.02)
        Path(environment["COMMIT_MARKER"]).touch()

    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(delete_inflight)
        run("restore.sh", folder, env_file, "--yes")
        pending.result(timeout=5)
    seeded_db.dispose()
    with seeded_db.connect() as connection:
        row = connection.execute(pii_text("SELECT body,deleted_at FROM feed_posts WHERE id=:id", reads=("feed_posts.body",)), {"id": post}).one()
        assert row.body == "(지운 글)" and row.deleted_at is not None
    calls = [json.loads(line) for line in Path(environment["CALL_LOG"]).read_text().splitlines()]
    stopped = next(i for i, args in enumerate(calls) if "stop" in args)
    exported = next(i for i, args in enumerate(calls) if "export" in args)
    dropped = next(i for i, args in enumerate(calls) if any("DROP DATABASE" in a for a in args))
    applied = next(i for i, args in enumerate(calls) if "apply" in args)
    started = next(i for i, args in enumerate(calls) if "start" in args)
    assert stopped < exported < dropped < applied < started
    assert calls[started][calls[started].index("start") + 1:] == ["api", "beat"]


def test_export_cli_uses_one_read_snapshot_while_another_transaction_deletes(seeded_db, monkeypatch):
    with seeded_db.begin() as connection:
        post = connection.scalar(pii_text("""INSERT INTO feed_posts(org_id,lane,author_id,body,status)
            VALUES (:org,'org',:author,:body,'published') RETURNING id""", writes={'body': 'feed_posts.body'}, defaults={'body': '[TEST] snapshot'}),
            {"org": seed.ORG, "author": seed.PARENT})

    @contextmanager
    def transaction():
        with seeded_db.begin() as connection:
            yield connection

    original = after_restore.rows
    calls = []

    def rows(connection, sql, **params):
        result = original(connection, sql, **params)
        if not calls:
            assert connection.exec_driver_sql("SHOW transaction_isolation").scalar() == "repeatable read"
            assert connection.exec_driver_sql("SHOW transaction_read_only").scalar() == "on"
            with seeded_db.begin() as writer:
                writer.execute(text("UPDATE feed_posts SET deleted_at=now() WHERE id=:id"), {"id": post})
        calls.append(sql)
        return result

    output = io.StringIO()
    monkeypatch.setattr(after_restore, "transaction", transaction)
    monkeypatch.setattr(after_restore, "rows", rows)
    monkeypatch.setattr(sys, "stdout", output)
    after_restore.main(["export", "--since", datetime.now(timezone.utc).isoformat()])
    data = json.loads(output.getvalue())
    assert data["version"] == 1 and str(post) not in {item["id"] for item in data["posts_deleted"]}
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT deleted_at IS NOT NULL FROM feed_posts WHERE id=:id"), {"id": post})
