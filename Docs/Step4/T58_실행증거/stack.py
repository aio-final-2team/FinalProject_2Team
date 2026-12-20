"""[TEST] 저장소 루트에서 실행. 임의 인증값은 최초 기동에만 사용한다."""
import os
import secrets
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = "yc-t58-10800"
IMAGE = PROJECT + ":local"
DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]
password = secrets.token_hex(20)
env = dict(PATH=os.environ["PATH"], HOME=os.environ["HOME"], API_IMAGE=IMAGE,
           POSTGRES_PASSWORD=password, JWT_SECRET=secrets.token_hex(32), TEST_TOKEN=secrets.token_hex(),
           DATABASE_URL=f"postgresql://yuchion:{password}@db:5432/yuchion",
           DATA_BACKEND="db", RUN_IN="worker", SERVER_API_PORT="25801", ANSWER_WRITER="graph",
           ANSWER_GATHER="fixed", CORS_ORIGINS="http://127.0.0.1:25801",
           VITE_API_BASE_URL="http://127.0.0.1:25801", INSTALL_PHOTO_AI="0")
compose = [*DOCKER, "compose", "--env-file", "/dev/null", "-p", PROJECT, "--profile", "worker",
           "-f", "compose.yaml", "-f", "infra/team-server/compose.server.yaml",
           "-f", str(HERE / "compose.test.yaml")]


def dc(*args):
    return subprocess.check_output([*compose, *args], env=env, text=True).strip()


def resources():
    return [subprocess.check_output([*DOCKER, kind, "ls", "-q", "--filter",
            "label=com.docker.compose.project=" + PROJECT, *extra], env=env, text=True).strip()
            for kind, extra in [("container", ["-a"]), ("volume", []), ("network", [])]]


if __name__ == "__main__":
    if sys.argv[1:] == ["up"]:
        assert not any(resources()), "시험 이름이 이미 사용 중"
        dc("up", "-d", "--no-build", "--wait", "--wait-timeout", "240",
           "fixture", "api", "worker", "beat", "redis", "db")
        print("[TEST]", dc("ps", "--format", "{{.Service}} {{.State}} {{.Health}}"))
    elif sys.argv[1:] == ["down"]:
        dc("down", "-v")
        assert not any(resources())
        print("[TEST] project containers, volumes, networks = 0")
