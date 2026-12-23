"""사진이 몰릴 때만 켜는 GPU 서버. 붙이지 않으면 지금 그대로이고, 붙이면 필요한 것만 열리는지 확인해요."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import ModuleType, SimpleNamespace

import pytest

from agents.photos import faces
from app import worker

ROOT = Path(__file__).resolve().parents[2]
SERVER = ("compose.yaml", "infra/team-server/compose.server.yaml")


def config(*files, **values):
    if not shutil.which("docker") or subprocess.run(["docker", "compose", "version"], capture_output=True, check=False).returncode:
        pytest.skip("Compose 검사는 Docker Compose가 필요해요.")
    env = dict(os.environ, POSTGRES_PASSWORD="test-only-password", DATABASE_URL="postgresql://test:password@db:5432/test",
               JWT_SECRET="test-server-compose-key-at-least-32-bytes", CORS_ORIGINS="https://app.example.invalid",
               VITE_API_BASE_URL="https://api.example.invalid", **values)
    args = [arg for name in files for arg in ("-f", name)]
    result = subprocess.run(["docker", "compose", "--env-file", "/dev/null", *args, "--profile", "worker", "config", "--format", "json"],
                            cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)["services"]


def test_link_opens_only_database_and_queue_on_the_private_address():
    plain, linked = config(*SERVER), config(*SERVER, "infra/gpu-worker/compose.link.yaml", GPU_LINK_IP="10.0.0.5")
    assert not plain["db"].get("ports") and not plain["redis"].get("ports")
    assert {(name, port["host_ip"], port["published"]) for name, service in linked.items() for port in service.get("ports", [])
            if port["host_ip"] != "127.0.0.1"} == {("db", "10.0.0.5", "5432"), ("redis", "10.0.0.5", "6379")}
    changed = {name for name in plain if plain[name] != linked[name]}
    assert changed == {"db", "redis"}


def test_gpu_worker_only_reads_what_the_base_server_shares(tmp_path):
    (tmp_path / "gpu.env").write_text("DATA_BACKEND=db\n")
    folder = tmp_path / "infra/gpu-worker"
    folder.mkdir(parents=True)
    shutil.copy(ROOT / "infra/gpu-worker/compose.gpu.yaml", folder)
    media = config(str(folder / "compose.gpu.yaml"), BASE_IP="10.0.0.5")["worker-media"]
    command = media["command"]
    assert command[command.index("-Q") + 1] == "media"  # 결과 파일을 쓰는 성장 영상은 기본 서버만 해요
    assert media["environment"]["PHOTO_INFER_DEVICE"] == "cuda"
    together = int(command[-2].removeprefix("--concurrency="))
    assert together == int(media["environment"]["PHOTO_INFER_CONCURRENCY"]) == 8
    assert int(media["environment"]["DB_POOL_SIZE"]) + 10 >= together * 2  # 한 장이 DB 연결을 두 개까지 겹쳐 써요
    assert sorted(re.split("[:=]", host, maxsplit=1)[0] for host in media["extra_hosts"]) == ["db", "redis"]
    assert all(volume["read_only"] for volume in media["volumes"])
    mounts = {volume["target"]: volume["source"] for volume in media["volumes"]}
    assert mounts["/media"] == "/mnt/yuchion/media"
    # 코드를 폴더로 붙이니, 이미지에 복사하는 코드·자료 폴더가 하나라도 빠지면 옛 판이 섞여요.
    for source, target in re.findall(r"^COPY (\S+) \./(\S+)$", (ROOT / "apps/api/Dockerfile").read_text(), re.M):
        if source.startswith(("db/", "apps/api/alembic", "apps/api/migrations", "apps/api/entrypoint")):
            continue  # 마이그레이션과 시드는 기본 서버의 API만 해요
        assert any(f"/app/{target}/".startswith(mount + "/") for mount in mounts), source


def test_share_publishes_committed_code_and_only_the_values_photos_need(tmp_path):
    config(*SERVER)  # Docker Compose가 없으면 건너뛰어요
    repo, share = tmp_path / "repo", tmp_path / "share"
    share.mkdir()
    env_file = repo / "infra/team-server/.env.server"
    for name in ("compose.yaml", "infra/team-server/compose.server.yaml", "infra/team-server/compose.sh", "infra/gpu-worker/share.sh", "apps/api/Dockerfile",
                 "apps/api/requirements.txt", "agents/__init__.py", "tools/ci_tests.py", "data/fixtures/README.md", "db/__init__.py"):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, repo / name) if (ROOT / name).exists() else (repo / name).touch()
    git = ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "-C", str(repo)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "test"], check=True)
    secret = "[TEST]-must-not-leave"
    env_file.write_text("DATABASE_URL=postgresql://test:password@db:5432/test\nPOSTGRES_PASSWORD=password\nCORS_ORIGINS=https://a.invalid\n"
                        f"VITE_API_BASE_URL=https://a.invalid\nCOMPOSE_PROFILES=worker\nJWT_SECRET={secret}\nOPENAI_API_KEY={secret}\nQA_PASSWORD={secret}\n")
    (repo / "agents/draft.py").write_text("커밋하지 않은 글")
    (tmp_path / "aws").write_text('#!/bin/bash\necho "$*" >> "$T/aws-calls"\n')
    (tmp_path / "aws").chmod(0o755)
    env = {key: value for key, value in os.environ.items() if key not in ("JWT_SECRET", "OPENAI_API_KEY", "QA_PASSWORD", "DATABASE_URL")}
    env.update(GPU_SHARE_DIR=str(share), PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path))

    def run(mode):
        subprocess.run(["bash", str(repo / "infra/gpu-worker/share.sh"), mode], env=env, check=True, capture_output=True, text=True)

    run("publish")
    run("publish")
    shared = [path for path in share.rglob("*") if path.is_file()]
    assert (share / "ready").exists() and not (share / "app/agents/draft.py").exists()
    assert not any(path.name == ".env.server" or secret in path.read_text(errors="ignore") for path in shared)
    values = dict(line.split("=", 1) for line in (share / "app/gpu.env").read_text().splitlines())
    assert values["DATABASE_URL"].endswith("@db:5432/test") and len(values["JWT_SECRET"]) >= 32
    assert (share / "app/gpu.env").stat().st_mode & 0o077 == 0
    # 라이브러리가 바뀐 첫 번째에만 미리 켜서 이미지를 만들게 해요
    assert (tmp_path / "aws-calls").read_text().count("start-instances") == 1


@pytest.mark.parametrize("providers,opens", [(["CUDAExecutionProvider", "CPUExecutionProvider"], True), (["CPUExecutionProvider"], False)])
def test_face_model_stops_when_the_gpu_is_missing(tmp_path, monkeypatch, providers, opens):
    folder = tmp_path / "models/buffalo_l"
    folder.mkdir(parents=True)
    for name in ("det_10g.onnx", "w600k_r50.onnx"):
        (folder / name).touch()
    part, asked, warmed = SimpleNamespace(model_file="det.onnx", session="기본"), [], []
    analysis, runtime = ModuleType("insightface.app"), ModuleType("onnxruntime")
    analysis.FaceAnalysis = lambda **kwargs: SimpleNamespace(models={"detection": part}, prepare=lambda **kwargs: None)
    runtime.SessionOptions = SimpleNamespace
    runtime.InferenceSession = lambda path, options, providers: asked.append(providers) or SimpleNamespace(
        get_providers=lambda: given, get_inputs=lambda: [SimpleNamespace(name="input")],
        run=lambda names, inputs: warmed.append(inputs["input"].shape))
    given = providers
    monkeypatch.setitem(sys.modules, "insightface.app", analysis)
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    monkeypatch.setattr(faces, "_PROVIDER", "CUDAExecutionProvider")
    faces._load_model.cache_clear()
    try:
        if opens:
            faces._model(str(tmp_path))
        else:
            with pytest.raises(RuntimeError, match="GPU"):
                faces._model(str(tmp_path))
    finally:
        faces._load_model.cache_clear()
    assert asked == [["CUDAExecutionProvider"]]
    assert warmed == ([(1, 3, 640, 640)] if opens else [])  # 첫 사진이 기다리지 않게 미리 한 번 돌려요


@pytest.mark.parametrize("device", [None, "cuda"])
def test_only_a_gpu_worker_quits_before_taking_photos(monkeypatch, device):
    def fail(path):
        raise RuntimeError("[TEST] no gpu")
    monkeypatch.setattr(worker, "enabled", lambda: True)
    monkeypatch.setattr(faces, "_model", fail)
    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setenv("PHOTO_INFER_DEVICE", device) if device else monkeypatch.delenv("PHOTO_INFER_DEVICE", raising=False)
    monkeypatch.setattr(worker.celery_app.amqp.queues, "_consume_from", {"media": None})
    sender = SimpleNamespace(app=worker.celery_app)
    if device:
        with pytest.raises(SystemExit):
            worker.warm_media_worker(sender)
    else:
        worker.warm_media_worker(sender)


@pytest.mark.parametrize("servers,counts,fails,expected", [
    ("i-1", [0, 99, 100, 300], False, ["start i-1"]),       # 기준부터 켜고, 켠 뒤 1분 안에는 다시 보내지 않아요
    ("i-1", [100, 0, 10, 0], False, ["start i-1", "stop i-1"]),  # 다 끝나면 한 번만 꺼요
    ("i-1", [0, 0], False, ["stop i-1"]),                   # 다시 시작했을 때 켜져 있던 서버도 꺼요
    ("i-1", [100, "없음", 50], True, ["start i-1"]),         # 못 켜거나 줄을 못 읽어도 멈추지 않아요
    ("i-1,i-2", [99, 100, 900], False, ["start i-1", "start i-2"]),   # 적힌 서버를 기준부터 한꺼번에 켜요
    ("i-1", [100, 11], False, ["start i-1"]),                    # 아직 기준의 10분의 1보다 많으면 안 꺼요
    ("i-1,i-2", [100, 0, 0], False, ["start i-1", "start i-2", "stop i-1", "stop i-2"]),   # 끌 때도 모두
])
def test_switch_turns_the_gpu_servers_on_and_off(tmp_path, servers, counts, fails, expected):
    fake = {
        # 잠깐 쉴 때마다 다음 값으로 넘어가고, 값이 떨어지면 끝나요. 숫자를 이름으로 써서 순서를 지켜요.
        "sleep": 'n=$(($(cat "$T/n" 2>/dev/null || echo 0) + 1)); echo $n > "$T/n"; [ -e "$T/count$n" ]',
        "docker": 'cat "$T/count$(cat "$T/n")"',
        "aws": f'echo "${{2%-instances}} $4" >> "$T/calls"; {"echo InsufficientInstanceCapacity >&2; exit 1" if fails else "echo stopped pending"}',
    }
    for name, body in fake.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    for number, count in enumerate(counts, 1):
        (tmp_path / f"count{number}").write_text(f"{count}\n")
    (tmp_path / "ready").touch()
    env_file = tmp_path / "server.env"
    # 꺼지는 때는 '잠잠해진 지 0초'로 줄여서 봐요. 아직 켜기 전인 줄에서는 끄기가 먼저 나가지 않게 큰 값을 써요.
    stop_after = 0 if expected[-1].startswith("stop") or 11 in counts else 999
    env_file.write_text(f"COMPOSE_PROJECT_NAME=test\nGPU_INSTANCE_ID={servers}\nGPU_START_AT=100\nGPU_STOP_AFTER={stop_after}\n")
    result = subprocess.run(["bash", str(ROOT / "infra/gpu-worker/switch.sh"), str(env_file)], capture_output=True, text=True,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), GPU_SHARE_DIR=str(tmp_path),
                                     STATE_DIRECTORY=str(tmp_path)), timeout=30, check=False)
    assert (tmp_path / "calls").read_text().splitlines() == expected, result.stdout + result.stderr
    assert ("기본 서버가 계속 정리해요" in result.stdout) == fails


def stopped_clock(tmp_path):
    """bash의 시계(SECONDS)를 0에서 멈춰 둬요. 스크립트가 처음 쉬기 전에도 시계를 읽어서, 느린 컴퓨터에서는 진짜 1초가 섞였어요."""
    (tmp_path / "clock").write_text("unset SECONDS; SECONDS=0\n")
    return str(tmp_path / "clock")


def run_switch(tmp_path, waiting, settings, broken="", new=(), hiccup="", kind="GPU", hook=""):
    """hiccup에 적은 때(초:서버)에는 켜기가 한 번 실패하고, hook은 쉴 때마다 $now를 보고 돌아요.
    밀린 사진 수(waiting)와 최근 1분에 온 사진 수(new)를 5초에 하나씩 보여 주며 스위치를 돌려요. 끈 서버는 390초 동안 꺼지는 중이라 그동안은 못 켜요."""
    (tmp_path / "waiting").write_text("\n".join(map(str, waiting)) + "\n")
    (tmp_path / "new").write_text("\n".join(map(str, new)) + "\n")
    (tmp_path / "ready").touch()
    (tmp_path / "stat").write_text("cpu 0 0 0 100 0 0 0 0 0 0\n")  # CPU는 늘 한가해요
    (tmp_path / "server.env").write_text("COMPOSE_PROJECT_NAME=test\nGPU_START_AT=100\n" + settings)
    (tmp_path / "docker").write_text('#!/bin/bash\nfile=waiting; [[ "$*" == *psql* || "$*" == *" photos" ]] && file=new\n[[ $1 == inspect ]] && exit\necho "$*" >> "$T/docker-calls"\nsed -n "$(($(cat "$T/now") / 5))p" "$T/$file"\n')
    (tmp_path / "aws").write_text("""#!/bin/bash
now=$(cat "$T/now") action=${2%-instances} id=$4 before=stopped after=pending
[[ -e $T/on-$id ]] && before=running after=running
(( now < $(cat "$T/off-$id" 2>/dev/null || echo 0) )) && before=stopping after=stopping
if [[ $action == start ]]; then
    [[ " $HICCUP " == *" $now:$id "* ]] && { echo RequestLimitExceeded >&2; exit 1; }
    [[ $before == stopping || $id == "$BROKEN" ]] && { echo "$now 못 켬 $id" >> "$T/calls"; echo IncorrectInstanceState >&2; exit 1; }
    touch "$T/on-$id"
elif [[ $before == running ]]; then
    rm "$T/on-$id"; echo $((now + 390)) > "$T/off-$id"; after=stopping
else
    after=$before
fi
[[ $before == "$after" ]] || echo "$now $action $id" >> "$T/calls"
echo "$before $after"
""")
    for name in ("aws", "docker"):
        (tmp_path / name).chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), GPU_SHARE_DIR=str(tmp_path), NODE_SHARE_DIR=str(tmp_path),
               STATE_DIRECTORY=str(tmp_path), BROKEN=broken, HICCUP=hiccup, HOOK=hook, BASH_ENV=stopped_clock(tmp_path), PROC_STAT=str(tmp_path / "stat"))
    # 실제로 기다리지 않고 bash의 시계(SECONDS)만 5초씩 앞으로 옮겨요.
    env["BASH_FUNC_sleep%%"] = f'() {{ now=$((${{now:-0}} + 5)); unset SECONDS; SECONDS=$now; echo $now > "$T/now"; eval "$HOOK"; (( now <= {len(waiting) * 5} )); }}'
    subprocess.run(["bash", str(ROOT / "infra/gpu-worker/switch.sh"), str(tmp_path / "server.env"), kind], timeout=60, check=False, capture_output=True, env=env)
    return (tmp_path / "calls").read_text().splitlines()


TOGETHER = "GPU_INSTANCE_ID=i-1,i-2\nGPU_STOP_AFTER=180\nGPU_LAST_STOP_AFTER=480\n"


@pytest.mark.parametrize("settings,again_after,expected", [
    # 한꺼번에 켜고, 한 대는 180초 뒤에, 마지막 한 대는 480초 뒤에 꺼요.
    (TOGETHER, None, ["5 start i-1", "5 start i-2", "190 stop i-2", "490 stop i-1"]),
    # 하나가 꺼지는 중에 또 몰리면 켜 둔 서버가 받고, 꺼지는 서버는 10초마다 다시 켜 봐요.
    (TOGETHER, 250, ["5 start i-1", "5 start i-2", "190 stop i-2", "255 못 켬 i-2", "265 못 켬 i-2", "275 못 켬 i-2", "755 stop i-1"]),
    # 둘 다 꺼지는 중이면 기본 서버가 정리하고, 먼저 꺼진 서버부터 켜요.
    (TOGETHER, 560, ["5 start i-1", "5 start i-2", "190 stop i-2", "490 stop i-1", "565 못 켬 i-1", "565 못 켬 i-2", "575 못 켬 i-1", "575 못 켬 i-2", "585 못 켬 i-1", "585 start i-2", "1065 stop i-2"]),
    # 한 대만 적으면 그 서버가 마지막 한 대예요.
    ("GPU_INSTANCE_ID=i-1\nGPU_STOP_AFTER=180\nGPU_LAST_STOP_AFTER=480\n", None, ["5 start i-1", "490 stop i-1"]),
    # 안 적으면 모두 같이 꺼요.
    ("GPU_INSTANCE_ID=i-1,i-2\nGPU_STOP_AFTER=180\n", None, ["5 start i-1", "5 start i-2", "190 stop i-1", "190 stop i-2"]),
])
def test_switch_uses_the_servers_that_can_start(tmp_path, settings, again_after, expected):
    waiting = [100, 100] + [0] * 110
    if again_after:
        waiting[again_after // 5:] = [100] * 5 + [0] * 110
    assert run_switch(tmp_path, waiting, settings) == expected


@pytest.mark.parametrize("new,expected", [
    # 오는 대로 정리해서 밀린 사진이 0이어도, 1분에 기준의 절반이 오는 동안에는 안 꺼요. 그친 뒤부터 180초·480초를 세요.
    ([50] * 40, ["5 start i-1", "5 start i-2", "380 stop i-2", "680 stop i-1"]),
    # 그보다 뜸하면 기본 서버에 맡기고 꺼요. DB를 못 읽을 때도 켜진 채로 남지 않아요.
    ([49] * 40, ["5 start i-1", "5 start i-2", "190 stop i-2", "490 stop i-1"]),
    (["psql: error"] * 40, ["5 start i-1", "5 start i-2", "190 stop i-2", "490 stop i-1"]),
])
def test_switch_stays_on_while_photos_keep_coming(tmp_path, new, expected):
    assert run_switch(tmp_path, [100, 100] + [0] * 140, TOGETHER, new=new) == expected


def test_switch_works_the_same_with_the_stores_outside(tmp_path):
    calls = run_switch(tmp_path, [100, 100] + [0] * 140, TOGETHER + 'SCALE_OUT="db redis media"\n', new=[50] * 40)
    assert calls == ["5 start i-1", "5 start i-2", "380 stop i-2", "680 stop i-1"]
    assert {call.split(" ", 2)[2] for call in (tmp_path / "docker-calls").read_text().splitlines()} == {
        "test-api-1 python - waiting media", "test-api-1 python - photos"}


def test_extra_servers_come_one_by_one_while_it_stays_busy(tmp_path):
    # 문의가 계속 밀려요. 한 대가 나눠 받아도 2분 뒤에 여전히 밀리면 한 대 더 켜고, 한가해지면 모두 꺼요.
    calls = run_switch(tmp_path, [20] * 30 + [0] * 130, "NODE_INSTANCE_ID=i-1,i-2\nNODE_STOP_AFTER=600\n", kind="NODE")
    assert calls == ["5 start i-1", "125 start i-2", "750 stop i-1", "750 stop i-2"]


def test_only_the_first_extra_server_stays_on_during_the_hours_we_set(tmp_path):
    # '5분 뒤'처럼 묻는 것도 같은 낮 12시에서 세요. 진짜 시계로 세면 밤 0시부터 아침 8시 25분까지 이 시험이 깨져요.
    (tmp_path / "date").write_text('#!/bin/bash\nafter=; [[ $1 == -d ]] && { after=" $2"; shift 2; }\nexec /bin/date -d "2026-12-23 12:00$after" "$@"\n')
    (tmp_path / "date").chmod(0o755)
    # 켜 두기로 한 시간에 바빠서 둘째를 켰어도, 한가해지면 둘째만 꺼요. 다시 바빠지면 또 켜요.
    calls = run_switch(tmp_path, [20] * 30 + [0] * 200 + [20] * 5, 'NODE_INSTANCE_ID=i-1,i-2\nNODE_STOP_AFTER=600\nNODE_KEEP_ON="1-5 08:30-18:30"\n', kind="NODE")
    assert calls == ["5 start i-1", "125 start i-2", "750 stop i-2", "1155 start i-2"]


def test_switch_remembers_the_running_servers_after_a_restart(tmp_path):
    assert run_switch(tmp_path, [100] * 5, TOGETHER) == ["5 start i-1", "5 start i-2"]
    today = subprocess.run(["date", "+%F"], env=dict(os.environ, TZ="Asia/Seoul"), capture_output=True, text=True, check=True).stdout.strip()
    (tmp_path / today).unlink()
    # 두 대가 켜진 채 스위치만 다시 시작해도 180초에 한 대, 480초에 마지막 한 대를 끄고, 켠 시간도 두 대로 세요.
    assert run_switch(tmp_path, [0] * 100, TOGETHER)[2:] == ["180 stop i-2", "480 stop i-1"]
    assert int((tmp_path / today).read_text()) == 180 * 2 + 300


def test_switch_goes_on_when_one_server_cannot_start(tmp_path):
    calls = run_switch(tmp_path, [100] * 5, "GPU_INSTANCE_ID=i-1,i-2\n", broken="i-1")
    assert calls == ["5 못 켬 i-1", "5 start i-2", "15 못 켬 i-1", "25 못 켬 i-1"]
    today = subprocess.run(["date", "+%F"], env=dict(os.environ, TZ="Asia/Seoul"), capture_output=True, text=True, check=True).stdout.strip()
    assert int((tmp_path / today).read_text()) == 25  # 켜 둔 시간에는 켜진 한 대만 넣어요


def test_switch_stops_a_running_server_whose_last_start_failed(tmp_path):
    # 밀려 있으면 1분마다 켜기를 다시 보내요. 그 한 번이 실패해도 켜져 있던 서버를 잊지 않고 180초 뒤에 꺼요.
    calls = run_switch(tmp_path, [100] * 13 + [0] * 110, TOGETHER, hiccup="65:i-1")
    assert calls == ["5 start i-1", "5 start i-2", "245 stop i-1", "545 stop i-2"]


def test_switch_counts_both_when_they_start_one_after_the_other(tmp_path):
    # 처음에는 i-2만, 10초 뒤에는 i-1만 켜졌어요. 둘 다 켜져 있으니 180초에 한 대, 480초에 마지막 한 대를 꺼요.
    calls = run_switch(tmp_path, [100] * 3 + [0] * 110, TOGETHER, hiccup="5:i-1 15:i-2")
    assert calls == ["5 start i-2", "15 start i-1", "195 stop i-2", "495 stop i-1"]


# share.sh publish가 서버를 직접 켜는 것과 같아요.
STARTS = 'for id in i-1 i-2; do aws ec2 start-instances --instance-ids $id >/dev/null; done'


def test_switch_stops_the_gpu_servers_a_deploy_turned_on(tmp_path):
    hook = f'(( now == 600 )) && {{ touch "$T/building"; {STARTS}; }}; (( now == 900 )) && touch -d "1 hour ago" "$T/building"'
    calls = run_switch(tmp_path, [0] * 290, TOGETHER, hook=hook)
    assert calls == ["600 start i-1", "600 start i-2", "1075 stop i-2", "1375 stop i-1"]


def test_daily_limit_waits_for_the_image_being_built(tmp_path):
    hook = '(( now == 5 )) && touch "$T/building"; (( now == 100 )) && touch -d "1 hour ago" "$T/building"'
    calls = run_switch(tmp_path, [100] * 30, "GPU_INSTANCE_ID=i-1\nGPU_DAILY_MINUTES=1\n", hook=hook)
    assert calls == ["5 start i-1", "100 stop i-1"]


@pytest.mark.parametrize("minutes,off_at", [(240, 1500), (1, 900)])
def test_switch_stops_the_extra_servers_a_deploy_turned_on(tmp_path, minutes, off_at):
    # 배포하는 동안은 하루 한도에 세지 않아요. 한도를 이미 다 쓴 날에도 배포가 켠 서버를 잊지 않고 꺼요.
    hook = f'(( now == 100 )) && rm "$T/ready"; (( now == 900 )) && {{ {STARTS}; touch "$T/ready"; }}'
    calls = run_switch(tmp_path, [0] * 310, f"NODE_INSTANCE_ID=i-1,i-2\nNODE_STOP_AFTER=600\nNODE_DAILY_MINUTES={minutes}\n", kind="NODE", hook=hook)
    assert calls == ["900 start i-1", "900 start i-2", f"{off_at} stop i-1", f"{off_at} stop i-2"]
    today = subprocess.run(["date", "+%F"], env=dict(os.environ, TZ="Asia/Seoul"), capture_output=True, text=True, check=True).stdout.strip()
    assert int((tmp_path / today).read_text()) <= 95 + 600 * 2 + 10


def test_switch_counts_the_daily_limit_for_every_server(tmp_path):
    calls = run_switch(tmp_path, [100] * 40, "GPU_INSTANCE_ID=i-1,i-2\nGPU_DAILY_MINUTES=3\n")
    assert calls == ["5 start i-1", "5 start i-2", "95 stop i-1", "95 stop i-2"]  # 두 대라 180초를 90초쯤에 다 써요


@pytest.mark.parametrize("blocked", ["배포 중", "하루 한도"])
@pytest.mark.parametrize("servers", ["i-1", "i-1,i-2"])
def test_switch_does_not_start_while_paused_or_over_the_daily_limit(tmp_path, blocked, servers):
    for name, body in {"sleep": 'n=$(($(cat "$T/n" 2>/dev/null || echo 0) + 1)); echo $n > "$T/n"; [ $n -le 3 ]',
                       "docker": "echo 500", "aws": 'echo "$2" >> "$T/calls"; echo running stopping'}.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    (tmp_path / "calls").touch()
    if blocked == "하루 한도":
        (tmp_path / "ready").touch()
        today = subprocess.run(["date", "+%F"], env=dict(os.environ, TZ="Asia/Seoul"), capture_output=True, text=True, check=True).stdout.strip()
        (tmp_path / today).write_text("600\n")
    env_file = tmp_path / "server.env"
    env_file.write_text(f"COMPOSE_PROJECT_NAME=test\nGPU_INSTANCE_ID={servers}\nGPU_START_AT=100\nGPU_DAILY_MINUTES=10\n")
    subprocess.run(["bash", str(ROOT / "infra/gpu-worker/switch.sh"), str(env_file)], timeout=30, check=False, capture_output=True,
                   env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), GPU_SHARE_DIR=str(tmp_path), STATE_DIRECTORY=str(tmp_path)))
    # 한도를 넘으면 켜진 셈 친 서버를 한 번씩 끄고, 그 뒤로는 켜지 않아요.
    assert (tmp_path / "calls").read_text().split() == (["stop-instances"] * len(servers.split(",")) if blocked == "하루 한도" else [])


@pytest.mark.parametrize("waiting, started", [(69, False), (70, True)])
def test_switch_starts_at_the_default_count_when_the_env_file_has_none(tmp_path, waiting, started):
    for name, body in {"sleep": 'n=$(($(cat "$T/n" 2>/dev/null || echo 0) + 1)); echo $n > "$T/n"; [ $n -le 3 ]',
                       "docker": f"echo {waiting}", "aws": 'echo "$2" >> "$T/calls"; echo stopped pending'}.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    for name in ("calls", "ready"):
        (tmp_path / name).touch()
    env_file = tmp_path / "server.env"
    env_file.write_text("COMPOSE_PROJECT_NAME=test\nGPU_INSTANCE_ID=i-1\n")
    subprocess.run(["bash", str(ROOT / "infra/gpu-worker/switch.sh"), str(env_file)], timeout=30, check=False, capture_output=True,
                   env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), GPU_SHARE_DIR=str(tmp_path), STATE_DIRECTORY=str(tmp_path)))
    assert ("start-instances" in (tmp_path / "calls").read_text().split()) == started


def test_switch_keeps_the_server_on_while_a_new_image_is_built(tmp_path):
    for name, body in {"sleep": 'n=$(($(cat "$T/n" 2>/dev/null || echo 0) + 1)); echo $n > "$T/n"; [ $n -le 3 ]',
                       "docker": "echo 0", "aws": 'echo "$2" >> "$T/calls"; echo running stopping'}.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)
    for name in ("calls", "ready", "building"):
        (tmp_path / name).touch()
    env_file = tmp_path / "server.env"
    env_file.write_text("COMPOSE_PROJECT_NAME=test\nGPU_INSTANCE_ID=i-1\nGPU_STOP_AFTER=0\n")

    def run():
        (tmp_path / "n").unlink(missing_ok=True)
        subprocess.run(["bash", str(ROOT / "infra/gpu-worker/switch.sh"), str(env_file)], timeout=30, check=False, capture_output=True,
                       env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), GPU_SHARE_DIR=str(tmp_path), STATE_DIRECTORY=str(tmp_path)))
        return (tmp_path / "calls").read_text().split()

    assert run() == []
    os.utime(tmp_path / "building", (0, 0))  # 오래된 표시는 무시하고 꺼요
    assert run() == ["stop-instances"]


@pytest.mark.parametrize("waits", [3, 1])  # 아무도 없어 보여도 상대가 표시를 다시 읽을 때까지 한 번은 기다려요
def test_pause_waits_until_the_gpu_worker_is_disconnected(tmp_path, waits):
    root = tmp_path / "repo"
    for name in ("infra/gpu-worker/share.sh", "infra/team-server/compose.sh"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, root / name)
    (root / "infra/team-server/.env.server").touch()
    (tmp_path / "exports").write_text("/srv/yuchion-gpu 172.31.0.9(ro)\n/media 172.31.0.9(ro)\n")
    (tmp_path / "ready").touch()
    (tmp_path / "waited").touch()
    (tmp_path / "docker").write_text('#!/bin/bash\n[[ "$*" == *redis-cli* ]] && echo "id=1 addr=172.18.0.4:5 name="\n'
                                     f'[[ "$*" == *redis-cli* && $(wc -l < "$T/waited") -lt {waits} ]] && echo "id=2 addr=172.31.0.9:5 name="\nexit 0\n')
    (tmp_path / "sleep").write_text('#!/bin/bash\necho >> "$T/waited"\n')
    for name in ("docker", "sleep"):
        (tmp_path / name).chmod(0o755)
    subprocess.run(["bash", str(root / "infra/gpu-worker/share.sh"), "pause"], check=True, timeout=30,
                   env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), GPU_SHARE_DIR=str(tmp_path), GPU_EXPORTS=str(tmp_path / "exports")))
    assert not (tmp_path / "ready").exists()
    assert (tmp_path / "waited").read_text().count("\n") == waits


def test_busy_worker_is_not_taken_for_an_idle_one():
    # 사진이 몰리면 20초 치 기록이 길어요. 그때도 일하는 중으로 봐야 정리하던 GPU 서버가 10분 만에 꺼지지 않아요.
    source = (ROOT / "infra/gpu-worker/worker.sh").read_text()
    check = re.search(r"elif (docker logs .+); then", source)[1]
    options = re.search(r"^set .+$", source, re.M)[0]
    for lines, busy in ((5000, True), (0, False)):
        script = f"""{options}
docker() {{ echo '사진 일꾼이 떴어요'; [[ {lines} = 0 ]] || for i in {{1..{max(lines, 1)}}}; do echo "Task yuchion.class_photo[$i] succeeded in 1s"; done; }}
box=worker; {check}"""
        assert (subprocess.run(["bash", "-c", script], timeout=30).returncode == 0) is busy


@pytest.mark.parametrize("deploy_at,off_at", [
    (0, 620),       # 뜨자마자 죽기를 되풀이하면 세 번째로 띄운 때(20초)부터 10분을 세고 서버를 꺼요
    (400, 1040),    # 그사이 배포가 있었으면 새 판이 뜬 때부터 다시 세 번을 봐 줘요
])
def test_gpu_server_turns_off_when_the_worker_keeps_dying(tmp_path, deploy_at, off_at):
    app, bin_ = tmp_path / "share/app", tmp_path / "bin"
    (app / "infra/gpu-worker").mkdir(parents=True)
    bin_.mkdir()
    (tmp_path / "share/ready").touch()
    (tmp_path / "env").write_text("BASE_IP=172.31.0.1\nBASE_MEDIA=/media\n")
    source = (ROOT / "infra/gpu-worker/worker.sh").read_text().replace("/etc/yuchion-gpu.env", str(tmp_path / "env")).replace("/mnt/yuchion", str(tmp_path))
    (app / "infra/gpu-worker/worker.sh").write_text(source)
    # docker ps가 늘 비어 있어서, 띄울 때마다 바로 죽은 것으로 보여요.
    for name, body in {"mountpoint": "exit 0", "docker": "exit 0", "systemctl": 'echo "$(cat "$T/now") $*" >> "$T/calls"'}.items():
        (bin_ / name).write_text(f"#!/bin/bash\n{body}\n")
        (bin_ / name).chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", T=str(tmp_path), DEPLOY_AT=str(deploy_at), BASH_ENV=stopped_clock(tmp_path))
    env["BASH_FUNC_sleep%%"] = """() { now=$((${now:-0} + 10)); unset SECONDS; SECONDS=$now; echo $now > "$T/now"
        (( now == DEPLOY_AT )) && rm "$T/share/ready"; (( now == DEPLOY_AT + 20 )) && touch "$T/share/ready"; (( now < 3000 )) || exit; }"""
    subprocess.run(["bash", str(app / "infra/gpu-worker/worker.sh")], timeout=60, check=False, capture_output=True, env=env)
    assert (tmp_path / "calls").read_text().splitlines() == [f"{off_at} poweroff"]
