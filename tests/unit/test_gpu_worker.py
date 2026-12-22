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


def test_gpu_worker_reads_code_photos_and_queue_from_the_base_server():
    media = config(*SERVER, "infra/gpu-worker/compose.gpu.yaml", GPU_LINK_IP="10.0.0.5", MEDIA_WORKER_CPUS="2")["worker-media"]
    assert media["image"] == "yuchion-api:gpu" and media["environment"]["PHOTO_INFER_DEVICE"] == "cuda"
    assert sorted(re.split("[:=]", host, maxsplit=1)[0] for host in media["extra_hosts"]) == ["db", "redis"]
    mounts = {volume["target"]: volume["source"] for volume in media["volumes"]}
    assert mounts["/media"] == "/mnt/yuchion/media"
    # 코드를 폴더로 붙이니, 이미지에 복사하는 코드·자료 폴더가 하나라도 빠지면 옛 판이 섞여요.
    for source, target in re.findall(r"^COPY (\S+) \./(\S+)$", (ROOT / "apps/api/Dockerfile").read_text(), re.M):
        if source.startswith(("db/", "apps/api/alembic", "apps/api/migrations", "apps/api/entrypoint")):
            continue  # 마이그레이션과 시드는 기본 서버의 API만 해요
        assert any(f"/app/{target}/".startswith(mount + "/") for mount in mounts), source


@pytest.mark.parametrize("providers,opens", [(["CUDAExecutionProvider", "CPUExecutionProvider"], True), (["CPUExecutionProvider"], False)])
def test_face_model_stops_when_the_gpu_is_missing(tmp_path, monkeypatch, providers, opens):
    folder = tmp_path / "models/buffalo_l"
    folder.mkdir(parents=True)
    for name in ("det_10g.onnx", "w600k_r50.onnx"):
        (folder / name).touch()
    part, asked = SimpleNamespace(model_file="det.onnx", session="기본"), []
    analysis, runtime = ModuleType("insightface.app"), ModuleType("onnxruntime")
    analysis.FaceAnalysis = lambda **kwargs: SimpleNamespace(models={"detection": part}, prepare=lambda **kwargs: None)
    runtime.SessionOptions = SimpleNamespace
    runtime.InferenceSession = lambda path, options, providers: asked.append(providers) or SimpleNamespace(get_providers=lambda: given)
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
    ("i-1", [100, 0, 0, 0], False, ["start i-1", "stop i-1"]),  # 다 끝나면 한 번만 꺼요
    ("i-1", [0, 0], False, ["stop i-1"]),                   # 다시 시작했을 때 켜져 있던 서버도 꺼요
    ("i-1", [100, "없음", 50], True, ["start i-1"]),         # 못 켜거나 줄을 못 읽어도 멈추지 않아요
    ("i-1,i-2", [150, 200, 900], False, ["start i-1", "start i-1", "start i-2"]),   # 기준의 두 배면 두 번째까지
    ("i-1,i-2", [100, 0, 0], False, ["start i-1", "stop i-1", "stop i-2"]),         # 끌 때는 모두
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
    env_file = tmp_path / "server.env"
    # 꺼지는 때는 '잠잠해진 지 0초'로 줄여서 봐요. 아직 켜기 전인 줄에서는 끄기가 먼저 나가지 않게 큰 값을 써요.
    stop_after = 0 if expected[-1].startswith("stop") else 999
    env_file.write_text(f"COMPOSE_PROJECT_NAME=test\nGPU_INSTANCE_ID={servers}\nGPU_START_AT=100\nGPU_STOP_AFTER={stop_after}\n")
    result = subprocess.run(["bash", str(ROOT / "infra/gpu-worker/switch.sh"), str(env_file)], capture_output=True, text=True,
                            env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path)), timeout=30, check=False)
    assert (tmp_path / "calls").read_text().splitlines() == expected, result.stdout + result.stderr
    assert ("기본 서버가 계속 정리해요" in result.stdout) == fails
