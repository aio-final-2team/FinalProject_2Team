"""배포 실패가 기동으로 이어지지 않고 서버 포트가 닫히는지 확인해요."""

import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("failure", ["locked", "dirty", "pull", "config", "missing-media", None])
def test_deployment_stops_before_starting_on_failure(tmp_path, failure):
    log = tmp_path / "calls"
    env_file = tmp_path / "server.env"
    env_file.write_text("# test\n")
    git = tmp_path / "git"
    git.write_text('''#!/usr/bin/env bash
echo "git $*" >> "$CALL_LOG"
if [[ "$1" == status && "$FAILURE" == dirty ]]; then echo ' M tracked'; fi
if [[ "$1" == pull && "$FAILURE" == pull ]]; then exit 42; fi
''')
    docker = tmp_path / "docker"
    docker.write_text('''#!/usr/bin/env bash
echo "docker $*" >> "$CALL_LOG"
if [[ "$*" == *'config --format json' ]]; then
  if [[ "$FAILURE" == missing-media ]]; then
    echo '{"name":"test","services":{"api":{"environment":{"RUN_IN":"worker"}}}}'
  else
    echo '{"name":"test","services":{"api":{"environment":{"RUN_IN":"worker"}},"worker-media":{}}}'
  fi
fi
if [[ "$*" == *'config --quiet' && "$FAILURE" == config ]]; then exit 42; fi
''')
    git.chmod(0o755)
    docker.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}",
               CALL_LOG=str(log), FAILURE=failure or "")
    log.touch()
    folder = os.open(ROOT, os.O_RDONLY)
    if failure == "locked":  # 복원이나 다른 배포가 도는 중
        fcntl.flock(folder, fcntl.LOCK_EX)
        env["LOCK_WAIT"] = "0"
    result = subprocess.run(["bash", str(ROOT / "infra/team-server/deploy.sh"), str(env_file)],
                            cwd=tmp_path, env=env, capture_output=True, text=True, check=False)
    os.close(folder)
    calls = log.read_text()
    assert (result.returncode == 0) == (failure is None), result.stderr
    assert ("up -d --build" in calls) == (failure is None)
    assert ("git pull --ff-only" in calls) == (failure not in ("locked", "dirty"))
    assert ("config --quiet" in calls) == (failure not in ("locked", "dirty", "pull"))


@pytest.mark.parametrize("line,linked", [("GPU_LINK_IP=10.0.0.5", True), ("GPU_LINK_IP=", False), ("", False)])
def test_every_compose_call_keeps_the_gpu_link_when_it_is_attached(tmp_path, line, linked):
    env_file, docker = tmp_path / "server.env", tmp_path / "docker"
    env_file.write_text(line + "\n")
    docker.write_text('#!/bin/bash\necho "$*"\n')
    docker.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", SERVER_ENV_FILE=str(env_file))
    result = subprocess.run([str(ROOT / "infra/team-server/compose.sh"), "up", "-d", "--no-build"], env=env, capture_output=True, text=True, check=True)
    assert result.stdout.startswith(f"compose --env-file {env_file} -f compose.yaml ") and result.stdout.endswith(" up -d --no-build\n")
    assert ("compose.link.yaml" in result.stdout) == linked


@pytest.mark.parametrize("backend", [None, "mock", "db"])
@pytest.mark.parametrize("override", [False, True])
@pytest.mark.parametrize("worker_profile", [False, True])
def test_server_compose_replaces_ports_and_preserves_database_volume(backend, override, worker_profile):
    if not shutil.which("docker"):
        pytest.skip("서버 Compose 검사는 Docker Compose가 필요해요.")
    version = subprocess.run(["docker", "compose", "version"], capture_output=True, check=False)
    if version.returncode:
        pytest.skip("Docker Compose 플러그인이 없어요.")
    env = dict(os.environ, POSTGRES_PASSWORD="test-only-password",
               DATABASE_URL="postgresql://test:password@db:5432/test",
               JWT_SECRET="test-server-compose-key-at-least-32-bytes",
               CORS_ORIGINS="https://app.example.invalid", VITE_API_BASE_URL="https://api.example.invalid",
               SERVER_API_PORT="18000", SERVER_WEB_PORT="15173")
    env.pop("COMPOSE_PROFILES", None)
    if backend is None:
        env.pop("DATA_BACKEND", None)
    else:
        env["DATA_BACKEND"] = backend
    image = "yuchion-api:test-restore" if override else "yuchion-api:local"
    if override:
        env["API_IMAGE"] = image
    else:
        env.pop("API_IMAGE", None)
    expected = {"SEED_DEMO": "false" if override else "true",
                "DAILY_NOTE_WRITER_TIMEOUT": "420" if override else "300",
                "NOTE_DRAFT_CONCURRENCY": "3" if override else "5",
                "ANSWER_WRITER": "graph" if override else "stub",  # DEPLOY.md 5-4 요청 처리 AI 스위치
                "OPENAI_API_KEY": "[TEST]-unused-model-key",
                "LAW_GO_KR_OC": "[TEST]-law-oc" if override else "",
                "DATA_GO_KR_API_KEY": "[TEST]-data-go-kr-key" if override else "",
                **{f"LLM_MODEL_{role}": f"[TEST]-{role}" for role in
                   ("DEFAULT", "SUPERVISOR", "DOCUMENT", "MEMORY", "CHECKER", "CODE")}}
    env.update(expected)
    if not override:
        env.pop("SEED_DEMO")
        env.pop("DAILY_NOTE_WRITER_TIMEOUT")
        env.pop("NOTE_DRAFT_CONCURRENCY")
        env.pop("ANSWER_WRITER")
        env.pop("LAW_GO_KR_OC")
        env.pop("DATA_GO_KR_API_KEY")
    command = ["docker", "compose", "--env-file", "/dev/null", "-f", "compose.yaml",
               "-f", "infra/team-server/compose.server.yaml"]
    if worker_profile:
        command += ["--profile", "worker"]
    result = subprocess.run([*command, "config", "--format", "json"],
                            cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    services = json.loads(result.stdout)["services"]
    assert set(services) == {"api", "web", "db"} | ({"worker", "worker-media", "beat", "redis"} if worker_profile else set())
    assert not services["db"].get("ports")
    assert services["db"]["volumes"][0]["source"] == "postgres_data"
    for service, port in [("api", "18000"), ("web", "15173")]:
        assert len(services[service]["ports"]) == 1
        assert services[service]["ports"][0]["host_ip"] == "127.0.0.1"
        assert services[service]["ports"][0]["published"] == port
    for name in (["api", "worker", "worker-media", "beat"] if worker_profile else ["api"]):
        assert services[name]["environment"]["DATA_BACKEND"] == (backend or "db")
        assert services[name]["image"] == image
        assert {key: services[name]["environment"][key] for key in expected} == expected
    assert services["web"]["depends_on"]["api"]["condition"] == "service_healthy"
    # API를 둘로 나누면 주소와 시작 명령만 달라요. 한도와 환경 값이 어긋나면 어느 쪽이 받느냐에 따라 결과가 달라져요.
    result = subprocess.run([*command, "--profile", "api2", "config", "--format", "json"], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    services = json.loads(result.stdout)["services"]
    differ = {key for key in services["api"] | services["api2"] if services["api"].get(key) != services["api2"].get(key)}
    assert differ == {"profiles", "entrypoint", "ports", "depends_on"}
    assert services["api2"]["ports"][0]["host_ip"] == "127.0.0.1" and services["api2"]["ports"][0]["published"] == "18001"
