"""백업·복원 스크립트가 --yes 없이는 아무것도 바꾸지 않고, 실패한 단계에서 멈추고, 보관 개수만 남기는지 본다."""

from contextlib import contextmanager
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONFIG = {"name": "yuchion-test", "volumes": {"media_data": {"name": "yuchion-test_media_data"}},
          "services": {"db": {"image": "pgvector/pgvector:pg16"}}}
# 가짜 docker: 부른 명령을 적고, FAIL에 든 낱말이 명령에 있으면 실패한다.
FAKE_DOCKER = f'''#!/usr/bin/env bash
echo "docker $*" >> "$CALL_LOG"
if [[ -n "$FAIL" && "$*" == *"$FAIL"* ]]; then exit 42; fi
case "$*" in
  *"config --format json"*) echo '{json.dumps(CONFIG)}' ;;
  *"--status running"*) [[ -n "${{DOWN:-}}" ]] || printf 'api\\napi2\\nworker\\nworker-media\\nbeat\\nweb\\ndb\\n' ;;
  *"--services"*) printf 'api\\napi2\\nworker\\nworker-media\\nbeat\\nweb\\ndb\\n' ;;
  *pg_dump*) echo "-- dump" ;;
  *"psql -q "*) cat >/dev/null ;;  # 진짜 psql처럼 덤프를 끝까지 읽어요. 안 읽고 끝나면 gunzip이 끊겨 141이 나요.
  *"--entrypoint tar"*) exit ${{TAR:-0}} ;;
  *alembic_version*) echo 0010 ;;
esac
'''


def run(tmp_path, script, *args, fail="", **env):
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir(exist_ok=True)
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    (tmp_path / "server.env").write_text("# test\n")
    log = tmp_path / "calls"
    log.write_text("")
    environment = dict(os.environ, PATH=f"{docker.parent}:{os.environ['PATH']}", CALL_LOG=str(log), FAIL=fail, **env)
    result = subprocess.run(["bash", str(ROOT / "infra/backup" / script), *map(str, args)], cwd=tmp_path,
                            env=environment, capture_output=True, text=True, check=False)
    return result, log.read_text()


@contextmanager
def open_lock():
    """배포가 도는 것처럼 저장소 폴더를 잠가요(infra/team-server/lock.sh)."""
    folder = os.open(ROOT, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        yield
    finally:
        os.close(folder)


def backup_folder(path):
    path.mkdir(parents=True)
    for name in ("db.sql.gz", "media.tar.gz"):
        (path / name).write_bytes(name.encode())
    sums = {name: hashlib.sha256(name.encode()).hexdigest() for name in ("db.sql.gz", "media.tar.gz")}
    (path / "meta.json").write_text(json.dumps({"created_at": "2026-11-23T05:00:00Z", "sha256": sums}))
    return path


def test_restore_without_yes_only_prints_steps_and_checks_files(tmp_path):
    backup = backup_folder(tmp_path / "backups" / "20261123T050000Z")
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env")
    assert result.returncode == 0, result.stderr
    assert [line for line in result.stdout.splitlines() if line.startswith("== ")][-1].startswith("== 6.")
    assert all(" config " in line for line in calls.splitlines()), calls
    (backup / "media.tar.gz").write_bytes(b"changed")
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes")
    assert result.returncode == 1 and "meta.json과 달라요" in result.stderr and " exec " not in calls


def test_restore_stops_at_the_failing_step(tmp_path):
    backup = backup_folder(tmp_path / "backups" / "20261123T050000Z")
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", fail=" stop ")
    assert result.returncode == 42
    assert "stop api api2 worker worker-media beat" in calls and "after_restore" not in calls
    assert "DROP DATABASE" not in calls


def test_restore_reads_changes_after_everyone_stopped_and_starts_them_again_if_it_cannot(tmp_path):
    # 뽑은 뒤에 지운 글은 다시 보이게 돼요. 그래서 먼저 멈추고 뽑아요.
    backup = backup_folder(tmp_path / "backups" / "20261123T050000Z")
    calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", fail="DROP DATABASE")[1]
    assert calls.index(" stop api ") < calls.index("after_restore export --since 2026-11-23T05:00:00Z") < calls.index("DROP DATABASE")
    assert " start " not in calls  # DB를 건드린 뒤에는 켜지 않아요
    for path in backup.glob("reapply-*"):
        path.unlink()
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", fail="after_restore export")
    assert result.returncode == 42 and "DROP DATABASE" not in calls
    assert calls.splitlines()[-1].endswith(" start api api2 worker worker-media beat") and not list(backup.glob("reapply-*.json"))


def test_restore_again_needs_the_changes_already_read_and_starts_everyone(tmp_path):
    backup = backup_folder(tmp_path / "backups" / "20261123T050000Z")
    (backup / "db.sql.gz").write_bytes(gzip.compress(b"-- dump"))
    meta = json.loads((backup / "meta.json").read_text())
    meta["sha256"]["db.sql.gz"] = hashlib.sha256((backup / "db.sql.gz").read_bytes()).hexdigest()
    (backup / "meta.json").write_text(json.dumps(meta))
    made = backup / "reapply-20261124T000000Z.json"
    made.write_text("{}")
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", DOWN="1")
    assert result.returncode == 1 and f"REAPPLY_FILE={made}" in result.stderr and " stop " not in calls
    # 지난번에 멈춘 채라 도는 서비스가 없어도 끝나면 켜요.
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", DOWN="1", REAPPLY_FILE=str(made))
    assert result.returncode == 0 and calls.splitlines()[-1].endswith(" start api api2 worker worker-media beat"), result.stderr


def test_restore_stops_when_current_db_is_unreadable_unless_skip_export(tmp_path):
    backup = backup_folder(tmp_path / "backups" / "20261123T050000Z")
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", fail="alembic_version")
    assert result.returncode == 1 and "SKIP_EXPORT=1" in result.stderr
    assert "after_restore" not in calls and calls.splitlines()[-1].endswith(" start api api2 worker worker-media beat") and "DROP DATABASE" not in calls
    # SKIP_EXPORT=1이면 export 없이 3단계로 넘어간다. 3단계를 일부러 실패시켜 거기까지 간 것만 본다.
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", fail="DROP DATABASE",
                        SKIP_EXPORT="1")
    assert result.returncode == 42 and "stop api api2 worker worker-media beat" in calls
    assert "alembic_version" not in calls and "after_restore" not in calls
    dry_run = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", SKIP_EXPORT="1")[0].stdout
    assert "== 2. 지금 DB에서 백업 뒤 변경 뽑기 (SKIP_EXPORT=1이라 건너뜀)" in dry_run


def test_restore_refuses_a_missing_reapply_file_before_touching_anything(tmp_path):
    backup = backup_folder(tmp_path / "backups" / "20261123T050000Z")
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes",
                        REAPPLY_FILE=str(tmp_path / "missing.json"))
    assert result.returncode == 1 and "REAPPLY_FILE이 없어요" in result.stderr
    assert " stop " not in calls and "DROP DATABASE" not in calls


def test_backup_keeps_only_newest_complete_folders(tmp_path):
    root = tmp_path / "backups"
    for stamp in ("20261101T000000Z", "20261102T000000Z", "20261103T000000Z"):
        backup_folder(root / stamp)
    (root / "20261104T000000Z.partial").mkdir()
    (root / "keep-me").mkdir()
    result, calls = run(tmp_path, "backup.sh", tmp_path / "server.env", BACKUP_DIR=str(root), BACKUP_KEEP="2")
    assert result.returncode == 0, result.stderr
    names = sorted(p.name for p in root.iterdir())
    assert names[:2] == ["20261103T000000Z", "20261104T000000Z.partial"] and names[-1] == "keep-me"
    new = root / names[2]
    assert json.loads((new / "meta.json").read_text())["alembic_version"] == "0010"
    assert "media:ro" in calls and len(names) == 4


@pytest.mark.parametrize("code,kept", [("1", True), ("2", False)])
def test_backup_survives_photos_changing_while_it_reads(tmp_path, code, kept):
    # tar는 읽는 사이에 파일이 바뀌거나 지워지면 1, 못 읽으면 2로 끝나요.
    root = tmp_path / "backups"
    result, _ = run(tmp_path, "backup.sh", tmp_path / "server.env", BACKUP_DIR=str(root), TAR=code)
    assert (result.returncode == 0) == kept and len(list(root.iterdir())) == kept


def test_backup_and_restore_wait_for_a_running_deploy(tmp_path):
    backup = backup_folder(tmp_path / "backups" / "20261123T050000Z")
    with open_lock():
        result, calls = run(tmp_path, "backup.sh", tmp_path / "server.env", BACKUP_DIR=str(tmp_path / "new"), LOCK_WAIT="0")
        assert result.returncode == 1 and "안 끝나서" in result.stderr and "pg_dump" not in calls and not (tmp_path / "new").exists()
        result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", LOCK_WAIT="0")
        assert result.returncode == 1 and "안 끝나서" in result.stderr and " stop " not in calls and "DROP DATABASE" not in calls
        assert run(tmp_path, "restore.sh", backup, tmp_path / "server.env", LOCK_WAIT="0")[0].returncode == 0  # 할 일만 볼 때는 기다리지 않아요
