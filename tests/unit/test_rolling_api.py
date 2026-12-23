"""API가 둘인 서버는 배포할 때 하나씩 바꿔요. 옛 코드가 못 버티는 DB 변경이면 먼저 멈춰요."""
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app import main
from app.maintenance.rolling import blocking

ROOT = Path(__file__).resolve().parents[2]


def deploy(tmp_path, *, two=True, ready=True, broken="", alive=("api", "api2")):
    log, env_file = tmp_path / "calls", tmp_path / "server.env"
    env_file.write_text("COMPOSE_PROFILES=worker,api2\n")
    for name, body in {"git": "exit 0", "sleep": "exit 0", "docker": f'''
all="$*"; echo "${{all##*compose.server.yaml }}" >> "$CALL_LOG"
case "$all" in
*"config --format json") echo '{{"name":"t","services":{{"api":{{"environment":{{"RUN_IN":"worker"}}}},"worker-media":{{}}}}}}' ;;
*"config --services") printf 'api\\nworker\\nworker-media\\nbeat\\nweb\\n{"api2" if two else ""}\\n' ;;
*"ps --format"*) printf '%s\\n' {" ".join(f'"{name} healthy"' for name in alive)} "worker healthy" ;;
*app.maintenance.rolling) exit {0 if ready else 1} ;;
*"--wait {broken or "없음"}") exit 1 ;;
esac'''}.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    result = subprocess.run(["bash", str(ROOT / "infra/team-server/deploy.sh"), str(env_file)], check=False, capture_output=True, text=True,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", CALL_LOG=str(log)))
    calls = [line for line in log.read_text().splitlines() if line.startswith(("exec", "stop", "up", "run"))]
    return result.returncode, [line.split(" -c ")[0] for line in calls]


def test_apis_are_replaced_one_at_a_time(tmp_path):
    code, calls = deploy(tmp_path)
    assert code == 0 and calls[1:] == [
        "run --rm --no-deps -T --entrypoint python api -m alembic",
        "exec -T api2 touch /tmp/leaving", "stop -t 40 api2", "up -d --no-deps --no-build --wait api2",
        "exec -T api touch /tmp/leaving", "stop -t 40 api", "up -d --no-deps --no-build --wait api", "up -d --no-build"]


def test_old_api_keeps_answering_when_the_new_one_does_not_start(tmp_path):
    code, calls = deploy(tmp_path, broken="api2")
    assert code != 0 and "stop -t 40 api" not in calls and not any("up -d --no-build" == call or "--build" in call for call in calls)


@pytest.mark.parametrize("alive,order", [(["api"], ["api2", "api"]), (["api2"], ["api", "api2"])])
def test_the_only_answering_api_is_replaced_last(tmp_path, alive, order):
    code, calls = deploy(tmp_path, alive=alive)
    assert code == 0 and [call.split()[-1] for call in calls if "--wait" in call] == order


def test_old_code_leaves_before_a_change_it_cannot_run_on(tmp_path):
    code, calls = deploy(tmp_path, ready=False)
    assert code == 0 and calls[1:] == ["stop -t 60 api2 worker worker-media beat", "up -d --build"]


def test_one_api_deploys_as_before(tmp_path):
    assert deploy(tmp_path, two=False) == (0, ["up -d --build"])


def test_health_tells_the_front_before_leaving_and_forgets_after_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "LEAVING", tmp_path / "leaving")
    main.LEAVING.touch()
    with TestClient(main.app) as client:  # 껐다 켜면 다시 받아요
        assert client.get("/health").status_code == 200
        main.LEAVING.touch()
        assert client.get("/health").status_code == 503


@pytest.mark.parametrize("marks,blocked", [([], []), ([True], []), ([True, None], ["r1"]), ([None], ["r0"])])
def test_only_marked_migrations_run_under_the_old_api(marks, blocked):
    steps = [SimpleNamespace(revision=f"r{n}", module=SimpleNamespace(**({} if mark is None else {"OLD_CODE_OK": mark}))) for n, mark in enumerate(marks)]
    script = SimpleNamespace(iterate_revisions=lambda head, current: steps if (head, current) == ("head", "old") else None)
    assert blocking(script, "old") == blocked
