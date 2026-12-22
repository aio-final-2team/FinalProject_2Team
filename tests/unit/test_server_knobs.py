"""서버 사양에 맞춰 바꾸는 설정이 실제로 전달되고, 비워 두면 지금 값 그대로인지 확인해요."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import ModuleType, SimpleNamespace

import pytest

from agents.photos import faces
from app.core import growth_videos

ROOT = Path(__file__).resolve().parents[2]
KNOBS = ("PHOTO_INFER_CONCURRENCY", "PHOTO_INFER_THREADS", "GROWTH_VIDEO_THREADS", "DB_POOL_SIZE", "OMP_NUM_THREADS")
LIMITS = ("API_CPUS", "API_MEM_LIMIT", "WORKER_CPUS", "WORKER_MEM_LIMIT", "MEDIA_WORKER_CPUS", "MEDIA_WORKER_MEM_LIMIT")


@pytest.mark.parametrize("values,expected", [
    ({}, [1, 0, "1", 5]),
    ({"PHOTO_INFER_CONCURRENCY": "3", "PHOTO_INFER_THREADS": "2", "GROWTH_VIDEO_THREADS": "4",
      "DB_POOL_SIZE": "20"}, [3, 2, "4", 20]),
    ({"PHOTO_INFER_CONCURRENCY": "0", "PHOTO_INFER_THREADS": "-1", "GROWTH_VIDEO_THREADS": "0",
      "DB_POOL_SIZE": "0"}, [1, 0, "1", 1]),
    ({"PHOTO_INFER_CONCURRENCY": "둘"}, None),
    ({"PHOTO_INFER_THREADS": "둘"}, None),
    ({"GROWTH_VIDEO_THREADS": "둘"}, None),
])
def test_photo_and_video_knobs_are_read_when_the_server_starts(values, expected):
    env = {key: value for key, value in os.environ.items() if key not in KNOBS}
    env.update(values, DATABASE_URL="postgresql://test:password@db:5432/test", PYTHONPATH=os.pathsep.join([str(ROOT), str(ROOT / "apps/api")]), PYTHONUTF8="1")
    result = subprocess.run([sys.executable, "-c", """
import json
from agents.photos import faces
from app.core import db, growth_videos
print(json.dumps([faces._INFER_SLOTS._value, faces._INFER_THREADS, growth_videos.THREADS, db.get_engine().pool.size()]))
"""], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    if expected is None:  # 숫자가 아니면 조용히 기본값으로 돌지 않고 기동에서 멈춰요
        assert result.returncode and "ValueError" in result.stderr
    else:
        assert json.loads(result.stdout.splitlines()[-1]) == expected, result.stderr


def test_face_threads_replace_the_sessions_insightface_made(tmp_path, monkeypatch):
    folder = tmp_path / "models/buffalo_l"
    folder.mkdir(parents=True)
    for name in ("det_10g.onnx", "w600k_r50.onnx"):
        (folder / name).touch()
    parts = {name: SimpleNamespace(model_file=f"{name}.onnx", session="기본") for name in ("detection", "recognition")}
    analysis = ModuleType("insightface.app")
    analysis.FaceAnalysis = lambda **kwargs: SimpleNamespace(models=parts, prepare=lambda **kwargs: None)
    runtime = ModuleType("onnxruntime")
    runtime.SessionOptions = SimpleNamespace
    runtime.InferenceSession = lambda path, options, providers: (path, options.intra_op_num_threads, providers)
    monkeypatch.setitem(sys.modules, "insightface.app", analysis)
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    monkeypatch.setattr(faces, "_INFER_THREADS", 2)
    faces._load_model.cache_clear()
    try:
        faces._model(str(tmp_path))
    finally:
        faces._load_model.cache_clear()
    assert [part.session for part in parts.values()] == [
        ("detection.onnx", 2, ["CPUExecutionProvider"]), ("recognition.onnx", 2, ["CPUExecutionProvider"])]


def test_growth_video_passes_threads_to_filter_and_encoder(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(growth_videos, "THREADS", "3")
    monkeypatch.setattr(growth_videos.subprocess, "run", lambda args, **kwargs: calls.append(args))
    growth_videos.encode(["a.jpg", "b.jpg"], tmp_path / "out.mp4")
    args = calls[0]
    assert args[args.index("-filter_complex_threads") + 1] == args[args.index("-threads") + 1] == "3"


@pytest.mark.parametrize("override", [False, True])
def test_server_compose_limits_and_knobs(override):
    if not shutil.which("docker") or subprocess.run(["docker", "compose", "version"], capture_output=True, check=False).returncode:
        pytest.skip("서버 Compose 검사는 Docker Compose가 필요해요.")
    env = {key: value for key, value in os.environ.items() if key not in (*KNOBS, *LIMITS, "MEDIA_WORKER_CPU_SHARES")}
    env.update(POSTGRES_PASSWORD="test-only-password", DATABASE_URL="postgresql://test:password@db:5432/test",
               JWT_SECRET="test-server-compose-key-at-least-32-bytes", CORS_ORIGINS="https://app.example.invalid",
               VITE_API_BASE_URL="https://api.example.invalid")
    if override:
        env.update(zip(LIMITS, ("1.5", "3g", "3", "4g", "3.5", "5g")), **dict(zip(KNOBS, "32194")), MEDIA_WORKER_CPU_SHARES="128")
    result = subprocess.run(["docker", "compose", "--env-file", "/dev/null", "-f", "compose.yaml", "-f",
                             "infra/team-server/compose.server.yaml", "--profile", "worker", "config", "--format", "json"],
                            cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    services = json.loads(result.stdout)["services"]
    names = ("api", "worker", "worker-media")
    limits = [(services[name]["cpus"], int(services[name]["mem_limit"]) // 2**20) for name in names]
    assert limits == ([(1.5, 3072), (3, 4096), (3.5, 5120)] if override else [(2, 3072), (3, 4096), (4, 4096)])
    assert [services[name].get("cpu_shares", 0) for name in names] == [0, 0, 128 if override else 0]
    for name in names:
        # OMP_NUM_THREADS는 값이 없으면 컨테이너에 넣지 않아요. 빈 글자를 넣으면 잘못된 값이라는 경고가 나요.
        assert [services[name]["environment"].get(key) for key in KNOBS] == (list("32194") if override else ["1", "0", "1", "5", None])
