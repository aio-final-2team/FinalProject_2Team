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
    assert calls == [f"{files} {command}" for command in ("config --quiet", "config --format json", "config --services", "up -d --build", "ps")]


def test_worker_only_node_builds_the_api_image_and_adds_files_in_order(tmp_path):
    result, calls = deploy(tmp_path, 'SCALE_OUT="db redis media node"', {"worker": {}})
    assert result.returncode == 0, result.stderr
    assert "-f infra/scale/db.yaml -f infra/scale/redis.yaml -f infra/scale/media.yaml -f infra/scale/node.yaml config" in calls[0]
    assert [call.split("node.yaml ")[1] for call in calls[2:]] == ["build api", "config --services", "up -d --build", "ps"]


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


def test_node_mounts_the_new_address_when_the_base_server_moves():
    # 이름이 같으면 Docker가 옛 주소의 볼륨을 그대로 써서, 기본 서버를 바꾼 뒤 추가 서버가 뜨지 못해요.
    names = {config(("db", "redis", "media", "node"), "api", MEDIA_NFS_HOST=host)["volumes"]["media_data"]["name"] for host in ("10.0.0.9", "10.0.0.10")}
    assert len(names) == 2


def test_node_first_kills_what_docker_brought_back_after_a_power_cut(tmp_path):
    log = tmp_path / "calls"
    (tmp_path / "docker").write_text(f'#!/usr/bin/env bash\necho "$*" >> "{log}"\nif [[ $1 == ps ]]; then printf "%s\\n" $LEFT; fi\n')
    # 정리한 다음 첫 할 일(폴더 붙이기)에 닿으면 멈춰요.
    (tmp_path / "mountpoint").write_text(f'#!/usr/bin/env bash\necho mount >> "{log}"\nkill $PPID\n')
    for name in ("docker", "mountpoint"):
        (tmp_path / name).chmod(0o755)
    for left, killed in (("old1 old2", ["kill old1 old2"]), ("", [])):
        log.unlink(missing_ok=True)
        subprocess.run(["bash", str(ROOT / "infra/scale/node.sh")], env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", LEFT=left),
                       capture_output=True, timeout=20, check=False)
        assert log.read_text().splitlines() == ["ps -q", *killed, "mount"]


def test_node_does_not_start_code_that_got_old_while_building(tmp_path):
    share, app, log = tmp_path / "share", tmp_path / "app", tmp_path / "calls"
    (share / "app/infra/team-server").mkdir(parents=True)
    (share / "app/infra/scale").mkdir()
    shutil.copy(ROOT / "infra/scale/node.sh", share / "app/infra/scale/node.sh")
    # 첫 이미지를 만드는 사이에 배포가 끝나 새 판이 나와요. 두 번째에는 아무 일도 없어요.
    compose = share / "app/infra/team-server/compose.sh"
    compose.write_text(f"""#!/usr/bin/env bash
echo "$1 $(cat sha)" >> "{log}"
if [[ $1 == build && $(cat sha) == old ]]; then rm "{share}/ready"; echo new > "{share}/app/sha"; touch "{share}/ready" -d tomorrow; fi
if [[ $1 == up ]]; then kill "$(cat "{tmp_path}/pid")"; fi
""")
    (share / "app/sha").write_text("old")
    (share / "ready").touch()
    for name, body in {"docker": "exit 0", "sleep": "exit 0", "mountpoint": "exit 0", "ip": "echo '10.0.0.1 dev ens5 src 10.0.0.6 uid 0'", "rsync": f'rm -rf "{app}"; cp -r "{share}/app" "{app}"'}.items():
        (tmp_path / name).write_text(f"#!/usr/bin/env bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    compose.chmod(0o755)
    Path(f"{app}.model").touch()
    subprocess.run(["bash", "-c", f'echo $$ > "{tmp_path}/pid"; exec bash "$0"', str(share / "app/infra/scale/node.sh")], timeout=20, check=False, capture_output=True,
                   env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", NODE_MOUNT=str(share), NODE_APP_DIR=str(app), BASE_IP="10.0.0.1"))
    assert log.read_text().splitlines() == ["build old", "build new", "up new"]
    # 추가 서버가 여러 대면 같은 폴더를 받아요. 포트는 저마다 제 주소로 열어요.
    assert "NODE_IP=10.0.0.6" in (app / "infra/team-server/.env.server").read_text().splitlines()


@pytest.mark.parametrize("base_gone", [False, True])
def test_node_stays_on_after_a_long_image_build(tmp_path, base_gone):
    share, app, log = tmp_path / "share", tmp_path / "app", tmp_path / "calls"
    (share / "app/infra/team-server").mkdir(parents=True)
    (share / "app/infra/scale").mkdir()
    shutil.copy(ROOT / "infra/scale/node.sh", share / "app/infra/scale/node.sh")
    (share / "app/infra/team-server/compose.sh").write_text("#!/bin/bash\n")
    (share / "app/infra/team-server/compose.sh").chmod(0o755)
    (share / "ready").touch()
    for name, body in {"docker": "exit 0", "mountpoint": "exit 0", "ip": "echo 'src 10.0.0.6 uid 0'", "systemctl": f'echo "$*" >> "{log}"',
                       "rsync": f'rm -rf "{app}"; cp -r "{share}/app" "{app}"'}.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    Path(f"{app}.model").touch()
    log.touch()
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", NODE_MOUNT=str(share), NODE_APP_DIR=str(app), BASE_IP="10.0.0.1")
    # 이미지를 만드는 데 700초가 걸린 것처럼 bash의 시계만 옮겨요. 한 바퀴 돌면 끝내요.
    gone = f'mv "{share}" "{share}.gone";' if base_gone else ""
    env["BASH_FUNC_timeout%%"] = f'() {{ shift; "$@" || return; if [[ $* == *" build "* ]]; then {gone} unset SECONDS; SECONDS=700; fi; }}'
    env["BASH_FUNC_sleep%%"] = "() { exit; }"
    subprocess.run(["bash", str(share / "app/infra/scale/node.sh")], timeout=20, check=False, capture_output=True, env=env)
    assert log.read_text().splitlines() == (["poweroff"] if base_gone else [])


def test_backup_refuses_when_data_lives_outside(tmp_path):
    env_file = tmp_path / "server.env"
    env_file.write_text('SCALE_OUT="db"\n')
    result = subprocess.run(["bash", str(ROOT / "infra/backup/backup.sh"), str(env_file)], capture_output=True, text=True,
                            env=dict(os.environ, BACKUP_DIR=str(tmp_path / "backups")), check=False)
    assert result.returncode == 1 and "서버 밖" in result.stderr and not (tmp_path / "backups").exists()


def publish(tmp_path, settings):
    """기본 서버에서 share.sh publish를 돌려요. (추가 서버가 받는 값, aws를 부른 기록)을 돌려줘요."""
    repo, node, share = (tmp_path / name for name in ("repo", "node", "share"))
    for path in (node, share):
        path.mkdir()
    for name in ("compose.yaml", "infra/team-server/compose.server.yaml", "infra/team-server/compose.sh", "infra/gpu-worker/share.sh",
                 "apps/api/Dockerfile"):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, repo / name)
    for name in ("agents", "tools", "data", "db"):
        (repo / name).mkdir()
        (repo / name / "a.txt").write_text("a")
    env_file = tmp_path / "server.env"
    env_file.write_text(f"COMPOSE_PROJECT_NAME=test\nJWT_SECRET=same-on-both\nCOMPOSE_PROFILES=worker\nGPU_LINK_IP=10.0.0.1\nNODE_START_AT=70\n{settings}")
    (tmp_path / "docker").write_text("""#!/bin/bash
[[ $1 == volume ]] && echo /var/lib/media || echo '{"services":{"worker-media":{"environment":{}}}}'
""")
    (tmp_path / "aws").write_text(f'#!/bin/bash\necho "$2 ${{*:4}}" >> {tmp_path}/calls; echo 1\n')
    for name in ("docker", "aws"):
        (tmp_path / name).chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", GPU_SHARE_DIR=str(share), NODE_SHARE_DIR=str(node),
               SERVER_ENV_FILE=str(env_file))
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "t"]):
        subprocess.run([*git, *args], check=True)
    subprocess.run(["bash", str(repo / "infra/gpu-worker/share.sh"), "publish"], env=env, check=True)
    made = node / "app/infra/team-server/.env.server"
    values = dict(line.split("=", 1) for line in made.read_text().splitlines())
    assert made.stat().st_mode & 0o077 == 0 and (node / "ready").exists()
    assert values["SCALE_OUT"] == "db redis media node" and values["COMPOSE_PROFILES"] == "api,worker" and values["JWT_SECRET"] == "same-on-both"
    assert not {"GPU_LINK_IP", "NODE_INSTANCE_ID", "NODE_START_AT"} & set(values)
    return values, (tmp_path / "calls").read_text()


def test_share_gives_the_node_addresses_of_the_base_server(tmp_path):
    values, calls = publish(tmp_path, "POSTGRES_PASSWORD=pw\nDATABASE_URL=postgresql://u:${POSTGRES_PASSWORD}@db:5432/y\nSCALE_OUT=\n"
                                      "NODE_IP=10.0.0.5\nNODE_INSTANCE_ID=i-node\n")
    assert values["DATABASE_URL"] == "postgresql://u:${POSTGRES_PASSWORD}@10.0.0.1:5432/y"
    assert values["CELERY_BROKER_URL"] == "redis://10.0.0.1:6379/0"
    assert (values["MEDIA_NFS_HOST"], values["MEDIA_NFS_PATH"]) == ("10.0.0.1", "/var/lib/media")
    # 배포 때마다 한 번 켜서 새 판의 이미지를 미리 만들어 둬요.
    assert "start-instances i-node " in calls


def test_share_keeps_the_addresses_of_what_lives_outside(tmp_path):
    outside = {"DATABASE_URL": "postgresql://u:pw@db.example.invalid:5432/y", "CELERY_BROKER_URL": "rediss://redis.example.invalid:6379/0",
               "MEDIA_NFS_HOST": "efs.example.invalid"}
    values, calls = publish(tmp_path, 'SCALE_OUT="db redis media"\nNODE_IP=10.0.0.5,10.0.0.6\nNODE_INSTANCE_ID=i-1,i-2\n'
                            + "".join(f"{name}={value}\n" for name, value in outside.items()))
    assert {name: values[name] for name in outside} == outside and "MEDIA_NFS_PATH" not in values
    assert "start-instances i-1 i-2 " in calls


@pytest.mark.parametrize("asked,code", [("172.31.0.9", 0), (None, 1)])
def test_deploy_stops_when_it_cannot_ask_the_outside_stores(tmp_path, asked, code):
    # 못 물어봤는데 '붙어 있는 서버 없음'으로 보고 지나가면 옛 코드가 새 DB에 써요.
    for name, body in {"docker": f"echo {asked}" if asked else "exit 1", "curl": f'echo "$*" >> "{tmp_path}/asked"; exit 7'}.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    env_file = tmp_path / "server.env"
    env_file.write_text('COMPOSE_PROJECT_NAME=test\nSCALE_OUT="db redis media"\nNODE_IP=10.0.0.5,10.0.0.6\nSERVER_API_PORT=18000\n')
    result = subprocess.run(["bash", str(ROOT / "infra/gpu-worker/share.sh"), "pause"], timeout=60, check=False, capture_output=True, text=True,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", SERVER_ENV_FILE=str(env_file), GPU_EXPORTS=str(tmp_path / "none"),
                                     GPU_SHARE_DIR=str(tmp_path), NODE_SHARE_DIR=str(tmp_path)))
    assert result.returncode == code and ("못 읽어서 멈춰요" in result.stderr) == bool(code)
    if not code:  # 추가 서버마다 아직 답하는지 물어봐요
        assert [line.split("/")[2] for line in (tmp_path / "asked").read_text().splitlines()] == ["10.0.0.5:18000", "10.0.0.6:18000"]


def node_switch(tmp_path, cpu, settings, api=10, queue=0, clock="2026-12-23 03:00"):
    """5초마다 도는 스위치를 cpu 줄 수만큼 돌려요. 시험 시계는 한 번에 1분씩 가요. (끝난 결과, [(한 일, 시각)])을 돌려줘요."""
    busy = idle = 0
    for number, percent in enumerate(cpu, 1):
        busy, idle = busy + percent, idle + 100 - percent
        (tmp_path / f"stat{number}").write_text(f"cpu {busy} 0 0 {idle} 0 0 0 0 0 0\n")
    for name, body in {"sleep": 'n=$(($(cat "$T/n" 2>/dev/null || echo 0) + 1)); echo $n > "$T/n"; i=0; for a in $API; do i=$((i + 1)); echo "usage_usec $((n * a * 50000))" > "$T/docker-abc$i.scope/cpu.stat"; done; '
                                '[ -e "$T/stat$n" ] && cp "$T/stat$n" "$T/stat"',
                       "date": 'n=$(cat "$T/n" 2>/dev/null || echo 0); [ "$1" = +%s%6N ] && echo "$((n * 5000000))" && exit; '
                               'more=0; [ "$1" = -d ] && more=${2% minutes} && shift 2; /bin/date -d "$CLOCK $((n - 1 + more)) minutes" "$@"',
                       "docker": f'[[ $1 == inspect ]] && echo abc1 abc2 && exit; [[ ${{!#}} == default ]] && echo {queue} || echo 0',
                       "aws": 'echo "${2%-instances} $(date +%H:%M)" >> "$T/calls"; echo stopped pending'}.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    for number in (1, 2):
        (tmp_path / f"docker-abc{number}.scope").mkdir()
    (tmp_path / "calls").touch()
    env_file = tmp_path / "server.env"
    env_file.write_text(f"COMPOSE_PROJECT_NAME=test\nNODE_INSTANCE_ID=i-1\n{settings}\n")
    result = subprocess.run(["bash", str(ROOT / "infra/gpu-worker/switch.sh"), str(env_file), "NODE"], timeout=60, check=False, capture_output=True, text=True,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), API=str(api), CLOCK=clock, PROC_STAT=str(tmp_path / "stat"),
                                     CGROUP=str(tmp_path), NODE_SHARE_DIR=str(tmp_path), STATE_DIRECTORY=str(tmp_path)))
    return result, [tuple(line.split()) for line in (tmp_path / "calls").read_text().splitlines()]


@pytest.mark.parametrize("cpu,api,queue,expected", [
    ([55] * 14, 10, 0, ["start"]),               # 1분 평균이 기준(50)을 넘으면 켜요
    ([90] * 6 + [10] * 10, 10, 0, []),           # 잠깐 튄 것으로는 켜지 않아요
    ([10] * 14, 95, 0, ["start"]),               # 코어가 남아도 API가 한 코어를 다 쓰면 켜요
    ([10] * 14, "95 95", 0, ["start"]),          # API가 둘이면 둘 다 바쁠 때 켜요
    ([10] * 14, "80 10", 0, []),                 # 하나만 바쁘면 다른 하나가 더 받을 수 있어요
    ([10] * 3, 10, 20, ["start"]),               # CPU가 낮아도 문의·알림장이 밀리면 켜요
    ([90] * 14 + [40] * 14, 10, 0, ["start"]),   # 켜는 기준과 끄는 기준 사이에서는 그대로 둬요
    ([90] * 14 + [10] * 14, 10, 0, ["start", "stop"]),
])
def test_node_switch_follows_one_minute_cpu_and_waiting_work(tmp_path, cpu, api, queue, expected):
    (tmp_path / "ready").touch()
    # 시계를 줄이려고 '잠잠한 지 0초'면 끄게 해요. 끄기를 보지 않는 줄에서는 큰 값을 써요.
    _, calls = node_switch(tmp_path, cpu, f"NODE_STOP_AFTER={0 if 'stop' in expected else 999}", api, queue)
    calls = [call for call, _ in calls]
    assert calls[-len(expected):] == expected if expected else not calls
    assert calls.count("start") <= 1


@pytest.mark.parametrize("clock,used,ready,expected", [
    ("2026-12-23 08:20", 0, True, [("start", "08:25")]),                      # 5분 앞서 켜서 08:30에는 이미 받아요
    ("2026-12-23 18:22", 0, True, [("start", "18:22"), ("stop", "18:30")]),   # 한가해도 18:30까지는 안 꺼요
    ("2026-12-26 12:00", 0, True, []),                                        # 토요일
    ("2026-12-23 12:00", 240 * 60, True, [("start", "12:00")]),               # 하루 한도를 다 썼어도 켜고, 더 세지 않아요
    ("2026-12-23 12:00", 0, False, []),                                       # 배포·복원 중
])
def test_node_stays_on_during_the_hours_we_set(tmp_path, clock, used, ready, expected):
    if ready:
        (tmp_path / "ready").touch()
    seconds = tmp_path / clock[:10]
    seconds.write_text(str(used))
    stop_after = 0 if expected[-1:] and expected[-1][0] == "stop" else 999
    _, calls = node_switch(tmp_path, [10] * 12, f'NODE_KEEP_ON="1-5 08:30-18:30"\nNODE_STOP_AFTER={stop_after}', clock=clock)
    assert calls == expected
    assert not used or seconds.read_text() == str(used)


def test_node_switch_refuses_hours_it_cannot_read(tmp_path):
    result, calls = node_switch(tmp_path, [10], "NODE_KEEP_ON=월-금 9시")
    assert result.returncode == 1 and "1-5 08:30-18:30" in result.stderr and not calls


@pytest.mark.parametrize("broken", ["redis-cli", "psql"])
def test_deploy_stops_when_it_cannot_ask_its_own_stores(tmp_path, broken):
    for name, body in {"docker": f'[[ "$*" == *{broken}* ]] && exit 1; echo "id=1 addr=172.18.0.4:5 name="', "curl": "exit 7", "sleep": "exit 0"}.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    env_file = tmp_path / "server.env"
    env_file.write_text("COMPOSE_PROJECT_NAME=test\nNODE_IP=10.0.0.5\n")
    result = subprocess.run(["bash", str(ROOT / "infra/gpu-worker/share.sh"), "pause"], timeout=60, check=False, capture_output=True, text=True,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", SERVER_ENV_FILE=str(env_file), GPU_EXPORTS=str(tmp_path / "none"),
                                     GPU_SHARE_DIR=str(tmp_path), NODE_SHARE_DIR=str(tmp_path)))
    assert result.returncode == 1 and "못 읽어서 멈춰요" in result.stderr


@pytest.mark.parametrize("port", ["SERVER_API_PORT=18000\n", ""])  # 안 적으면 Compose처럼 18000이에요
@pytest.mark.parametrize("answers,code", [(False, 0), (True, 1)])
def test_deploy_stops_while_the_node_still_answers(tmp_path, answers, code, port):
    # 갑자기 꺼진 서버의 연결은 넘어가지만, 아직 답하는 추가 서버를 두고 가면 옛 코드가 새 DB에 써요.
    (tmp_path / "ready").touch()
    for name, body in {"docker": 'echo "id=1 addr=172.18.0.4:5 name="', "curl": f'[[ "$*" == *:18000/* ]] && exit {0 if answers else 7}; exit 3', "sleep": "exit 0"}.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    env_file = tmp_path / "server.env"
    env_file.write_text(f"COMPOSE_PROJECT_NAME=test\nNODE_IP=10.0.0.5\n{port}")
    result = subprocess.run(["bash", str(ROOT / "infra/gpu-worker/share.sh"), "pause"], timeout=60, check=False,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", SERVER_ENV_FILE=str(env_file),
                                     GPU_SHARE_DIR=str(tmp_path), NODE_SHARE_DIR=str(tmp_path)))
    assert result.returncode == code and not (tmp_path / "ready").exists()
