"""복원 전 의미 검증·OpenPGP 상태 검사·키 생성 실패의 비파괴 경계."""

import copy
import json
import os
import re
import subprocess
import sys
from uuid import UUID

import pytest

from app.maintenance import after_restore
from app.maintenance.reapply_schema import validate
import test_backup_scripts
from test_backup_scripts import ROOT, backup_folder, run

ID = "00000000-0000-0000-0000-000000000001"
TIME = "2026-12-20T05:00:00+00:00"


def payload():
    row = {"id": ID, "org_id": ID, "deleted_at": TIME}
    return {"version": 1, "since": TIME, "exported_at": TIME, "posts_deleted": [row],
            "posts_hidden": [{"id": ID, "org_id": ID}], "memories_deleted": [{**row, "id": 1}],
            "withdrawn_children": [{"child_id": ID, "org_id": ID, "at": TIME}],
            "comments_deleted": [dict(row)], "records_deleted": [dict(row)],
            "accounts_withdrawn": [{"id": ID, "deleted_at": TIME}],
            "orgs_purged": [{"org_id": ID, "purged_at": TIME, "counts": {"organizations": 1}}],
            "events": [{"org_id": ID, "actor_type": "user", "actor_id": ID, "agent_name": None,
                        "action": "photo_scope_changed", "detail": {"withdrawn": True, "child_id": ID},
                        "created_at": TIME}]}


def test_reapply_legacy_optional_keys_and_native_export_types_remain_compatible():
    data = payload()
    for key in ("version", "comments_deleted", "records_deleted", "accounts_withdrawn", "orgs_purged"):
        data.pop(key)
    data["withdrawn_children"][0].pop("at")
    data["posts_hidden"][0]["id"] = UUID(ID)
    data["photo_scopes"] = [{"old": "ignored"}]
    before = copy.deepcopy(data)
    assert validate(data) is data and data == before


@pytest.mark.parametrize("path,value", [
    (("version",), 2), (("version",), True), (("posts_deleted",), {}),
    (("posts_hidden",), [None]), (("events",), "private-marker"),
    (("since",), "private-marker"), (("exported_at",), "2026-12-20T00:00:00"),
    (("posts_deleted", 0, "id"), "private-marker"),
    (("memories_deleted", 0, "deleted_at"), None),
    (("memories_deleted", 0, "id"), ID), (("memories_deleted", 0, "id"), True),
    (("memories_deleted", 0, "id"), -1), (("memories_deleted", 0, "id"), 2**63),
    (("withdrawn_children", 0, "at"), "private-marker"),
    (("records_deleted",), None), (("accounts_withdrawn", 0, "id"), 1),
    (("events", 0, "actor_type"), []), (("events", 0, "actor_id"), "private-marker"),
    (("events", 0, "agent_name"), {}), (("events", 0, "detail"), []),
    (("events", 0, "detail", "child_id"), "private-marker"),
    (("events", 0, "action"), "unsupported"),
    (("events", 0, "detail", "value"), float("nan")),
    (("events", 0, "detail", "value"), float("inf")),
    (("orgs_purged", 0, "counts"), []), (("orgs_purged", 0, "counts", "organizations"), True),
])
def test_reapply_rejects_all_values_before_database_mutation(path, value):
    data = payload()
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValueError) as error:
        after_restore.apply(None, data)
    assert "private-marker" not in str(error.value)


@pytest.mark.parametrize("key", ["posts_deleted", "posts_hidden", "memories_deleted", "withdrawn_children", "events"])
def test_required_reapply_lists_cannot_be_omitted(key):
    data = payload()
    del data[key]
    with pytest.raises(ValueError):
        validate(data)


def crypt(mode, data, **environment):
    return subprocess.run(["bash", "-c", 'source infra/backup/common.sh; backup_crypt "$1"', "bash", mode],
                          cwd=ROOT, input=data, capture_output=True, env={**os.environ, **environment})


@pytest.mark.parametrize("compressed", [False, True])
def test_unencrypted_openpgp_is_rejected_even_when_gpg_itself_succeeds(tmp_path, compressed):
    message = b"[TEST] synthetic backup only"
    stored = subprocess.run(["gpg", "--no-options", "--homedir", str(tmp_path), "--batch", "--output", "-",
                             "--compress-algo", "ZIP" if compressed else "none", "--store"],
                            input=message, capture_output=True, check=True).stdout
    # gpg가 읽을 수 있는 정상 비암호화 자료도 인증된 백업으로 인정하지 않아요.
    assert subprocess.run(["gpg", "--homedir", str(tmp_path), "--batch", "--decrypt"], input=stored,
                          capture_output=True, check=True).stdout == message
    result = crypt("decrypt", stored)
    assert result.returncode != 0 and "인증된 대칭 암호화" in result.stderr.decode()
    sealed = crypt("encrypt", message)
    assert sealed.returncode == 0
    opened = crypt("decrypt", sealed.stdout)
    assert opened.returncode == 0 and opened.stdout == message


@pytest.mark.parametrize("invalid", [{}, {"version": 7}, {"since": "private-marker"},
    {**payload(), "posts_deleted": [{"id": "private-marker", "org_id": ID, "deleted_at": TIME}]}])
def test_authenticated_but_invalid_reapply_stops_before_stop_or_drop(tmp_path, invalid):
    backup = backup_folder(tmp_path / "backup")
    reapply = tmp_path / "reapply.json.gpg"
    sealed = crypt("encrypt", json.dumps(invalid).encode())
    assert sealed.returncode == 0
    reapply.write_bytes(sealed.stdout)
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", REAPPLY_FILE=str(reapply))
    assert result.returncode != 0
    assert " stop " not in calls and "DROP DATABASE" not in calls and " start " not in calls
    assert "private-marker" not in result.stdout + result.stderr


@pytest.mark.parametrize("mode", ["success", "existing", "write-failure"])
def test_runbook_key_merge_uses_pipe_without_key_files(tmp_path, mode):
    document = (ROOT / "Docs/Step5/개인정보_암호화_적용_절차.md").read_text()
    start = document.index("maint -m app.maintenance.pii_keys new |")
    end = document.index("\nPY", start) + 3
    command = document[start:end]
    env_file = tmp_path / "server.env"
    env_file.write_text("POSTGRES_DB=test\n" + ("PII_KEYS=existing\n" if mode == "existing" else ""))
    previous = env_file.read_text()
    script = "set -Eeuo pipefail\nmaint() { " + sys.executable + " -m app.maintenance.pii_keys new; };\n" + command
    if mode == "write-failure":
        # 문서 본문은 그대로 실행하고, 실제 환경 파일 쓰기 경계에서만 실패를 주입해요.
        script = """set -Eeuo pipefail
python3() { %s -c 'from pathlib import Path
import sys
def fail(*args, **kwargs):
    raise OSError("[TEST] fixed write failure")
Path.write_text = fail
sys.argv = sys.argv[1:]
exec(compile(Path(sys.argv[0]).read_text(), sys.argv[0], "exec"))' "$@"; }
""" % sys.executable + script
    result = subprocess.run(["bash", "-c", script], cwd=ROOT, capture_output=True, text=True,
                            env={**os.environ, "SERVER_ENV_FILE": str(env_file), "TMPDIR": str(tmp_path),
                                 "PYTHONPATH": f"{ROOT / 'apps/api'}:{ROOT}"})
    assert result.returncode == (0 if mode == "success" else 1), result.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["server.env"]
    if mode in ("existing", "write-failure"):
        assert env_file.read_text() == previous
    if mode == "success":
        assert "PII_KEYS=" in env_file.read_text() and "DB_SUPPORT_URL=" in env_file.read_text()
    assert "PII_KEYS=" not in result.stdout + result.stderr


def test_runbook_shell_blocks_parse_and_secret_check_never_prints_values():
    document = (ROOT / "Docs/Step5/개인정보_암호화_적용_절차.md").read_text()
    for block in re.findall(r"```bash\n(.*?)\n```", document, re.S):
        assert subprocess.run(["bash", "-n"], input=block, text=True, capture_output=True).returncode == 0
    document = (ROOT / "infra/DEPLOY.md").read_text()
    command = next(line for line in document.splitlines() if "비밀 설정 있음·길이 조건 충족" in line)
    snippet = command.split("python -c '", 1)[1][:-1]
    result = subprocess.run([sys.executable, "-c", snippet], capture_output=True, text=True,
                            env={**os.environ, "OPENAI_API_KEY": "private-marker", "JITSI_APP_SECRET": "private-marker" * 3,
                                 "JWT_SECRET": "private-marker" * 3})
    assert result.returncode == 0 and "private-marker" not in result.stdout + result.stderr


@pytest.mark.parametrize("failure", [" ps --services", "after_restore export"])
def test_service_query_or_export_failure_never_drops_or_restarts(tmp_path, failure):
    backup = backup_folder(tmp_path / "backup")
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes", fail=failure)
    assert result.returncode == (42 if failure == " ps --services" else 1)
    assert "DROP DATABASE" not in calls and " start " not in calls
    assert (" stop api" in calls) == (failure == "after_restore export")
    assert not list(backup.glob("*.partial"))


def test_generated_invalid_export_is_validated_before_drop(tmp_path, monkeypatch):
    backup = backup_folder(tmp_path / "backup")
    monkeypatch.setattr(test_backup_scripts, "FAKE_DOCKER", test_backup_scripts.FAKE_DOCKER.replace(
        'case "$*" in', 'case "$*" in\n  *"after_restore export"*) echo \'{}\' ;;'))
    result, calls = run(tmp_path, "restore.sh", backup, tmp_path / "server.env", "--yes")
    assert result.returncode != 0 and " stop api" in calls
    assert "DROP DATABASE" not in calls and " start " not in calls
    assert not list(backup.glob("*.partial"))
