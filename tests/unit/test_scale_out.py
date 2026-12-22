"""서버를 늘리는 설정은 켤 때만 끼어들고, 켜면 필요한 것만 뜨는지 확인해요."""

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
BASE = ["compose.yaml", "infra/team-server/compose.server.yaml"]


def config(parts=(), profiles="worker", **values):
    if not shutil.which("docker") or subprocess.run(["docker", "compose", "version"], capture_output=True, check=False).returncode:
        pytest.skip("Docker Compose가 필요해요.")
    env = dict(PATH=os.environ["PATH"], HOME=os.environ.get("HOME", "/"), COMPOSE_PROJECT_NAME="test-scale", COMPOSE_PROFILES=profiles,
               RUN_IN="worker", POSTGRES_PASSWORD="test-only-password", JWT_SECRET="test-server-compose-key-at-least-32-bytes",
               DATABASE_URL="postgresql://test:password@db.example.invalid:5432/test?sslmode=require",
               CELERY_BROKER_URL="rediss://redis.example.invalid:6379/0", CORS_ORIGINS="https://app.example.invalid",
               VITE_API_BASE_URL="https://api.example.invalid", MEDIA_NFS_HOST="10.0.0.9", NODE_IP="10.0.0.5")
    env.update(values)
    files = [arg for path in [*BASE, *(f"infra/scale/{part}.yaml" for part in parts)] for arg in ("-f", path)]
    result = subprocess.run(["docker", "compose", "--env-file", "/dev/null", *files, "config", "--format", "json"],
                            cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def deploy(tmp_path, setting, services):
    """docker·git을 부른 순서만 남기고 실제로 띄우지 않아요."""
    log, env_file = tmp_path / "calls", tmp_path / "server.env"
    env_file.write_text(setting + "\n")
    (tmp_path / "git").write_text("#!/usr/bin/env bash\n")
    (tmp_path / "docker").write_text(f"""#!/usr/bin/env bash
echo "$*" >> "{log}"
if [[ "$*" == *'--format json' ]]; then echo '{json.dumps({"name": "test", "services": services})}'; fi
""")
    for name in ("git", "docker"):
        (tmp_path / name).chmod(0o755)
    result = subprocess.run(["bash", str(ROOT / "infra/team-server/deploy.sh"), str(env_file)], cwd=tmp_path,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"), capture_output=True, text=True, check=False)
    return result, log.read_text().splitlines()


@pytest.mark.parametrize("setting", ["", "SCALE_OUT="])
def test_empty_setting_deploys_exactly_the_same_files(tmp_path, setting):
    result, calls = deploy(tmp_path, setting, {"api": {"environment": {"RUN_IN": "worker"}}, "worker-media": {}})
    files = f"compose --env-file {tmp_path / 'server.env'} -f {BASE[0]} -f {BASE[1]}"
    assert result.returncode == 0, result.stderr
    assert calls == [f"{files} {command}" for command in ("config --quiet", "config --format json", "up -d --build", "ps")]


def test_worker_only_node_builds_the_api_image_and_adds_files_in_order(tmp_path):
    result, calls = deploy(tmp_path, 'SCALE_OUT="db redis media node"', {"worker": {}})
    assert result.returncode == 0, result.stderr
    assert "-f infra/scale/db.yaml -f infra/scale/redis.yaml -f infra/scale/media.yaml -f infra/scale/node.yaml config" in calls[0]
    assert [call.split("node.yaml ")[1] for call in calls[2:]] == ["build api", "up -d --build", "ps"]


def test_outside_stores_replace_local_containers_only():
    before, after = config(), config(("db", "redis", "media"))
    assert set(before["services"]) - set(after["services"]) == {"db", "redis"}
    volume = after["volumes"]["media_data"]
    # 이름이 달라야 원래 서버 안 사진 볼륨이 남아서 되돌릴 수 있어요.
    assert volume["name"] == "test-scale_media_shared" != before["volumes"]["media_data"]["name"]
    assert volume["driver_opts"]["type"] == "nfs" and "addr=10.0.0.9," in volume["driver_opts"]["o"]
    for name, service in after["services"].items():
        old = before["services"][name]
        assert {k: v for k, v in service.items() if k != "depends_on"} == {k: v for k, v in old.items() if k != "depends_on"}
        assert not {"db", "redis"} & set(service.get("depends_on") or {})


@pytest.mark.parametrize("profiles,expected", [("api,worker", {"api", "worker", "worker-media"}), ("api", {"api"}),
                                               ("worker", {"worker", "worker-media"})])
def test_node_runs_only_what_was_picked_and_never_migrates(profiles, expected):
    services = config(("db", "redis", "media", "node"), profiles)["services"]
    assert set(services) == expected
    assert not any("beat" in (service.get("command") or []) for service in services.values())
    if "api" in expected:
        api = services["api"]
        assert api["entrypoint"] == ["uvicorn"] and api["command"][0] == "app.main:app"
        assert [(p["host_ip"], p["target"]) for p in api["ports"]] == [("10.0.0.5", 8000)]


def test_backup_refuses_when_data_lives_outside(tmp_path):
    env_file = tmp_path / "server.env"
    env_file.write_text('SCALE_OUT="db"\n')
    result = subprocess.run(["bash", str(ROOT / "infra/backup/backup.sh"), str(env_file)], capture_output=True, text=True,
                            env=dict(os.environ, BACKUP_DIR=str(tmp_path / "backups")), check=False)
    assert result.returncode == 1 and "서버 밖" in result.stderr and not (tmp_path / "backups").exists()
