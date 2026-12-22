"""사진은 서버 안에서만 읽어요. 시험은 사진 해시로 고정값을 찾아요."""

import base64
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from threading import Lock

import numpy as np
from PIL import Image, ImageOps

from agents.photos import audit

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "virtual_photos"
DET_SCORE = 0.6
_MODEL_LOCK = Lock()
# 워커 스레드 4개가 한 모델을 동시에 돌리면 CPU 2개를 서로 뺏어 다 같이 느려져요. 얼굴 찾기는 한 번에 하나씩 해요.
_INFER_LOCK = Lock()


@dataclass
class Face:
    box: list[float]
    det: float
    emb: np.ndarray


def fixture_manifest():
    """기동 시드와 고정값 생성에 쓰는 두 반의 가상 사진 목록이에요."""
    manifests = [json.loads((FIXTURE_DIR / path).read_text()) for path in ("manifest.json", "sun/manifest.json")]
    return {key: [row for manifest in manifests for row in manifest[key]] for key in ("children", "photos")}


@lru_cache(maxsize=1)
def fixture_photos():
    return json.loads((FIXTURE_DIR / "face_embeddings.json").read_text())["photos"]


def fixture_faces(image_bytes):
    rows = fixture_photos().get(sha256(image_bytes).hexdigest(), {}).get("faces", [])
    return [Face(row["box"], row["det"], np.frombuffer(base64.b64decode(row["emb"]), dtype="<f2").astype(float))
            for row in rows if row["det"] >= DET_SCORE]


@lru_cache(maxsize=1)
def _load_model(model_dir):
    # 빠진 가중치를 실행 중에 내려받지 않아요. 빌드할 때 두 파일을 준비해요.
    folder = Path(model_dir).expanduser() / "models" / audit.MODEL
    if not all((folder / name).is_file() for name in ("det_10g.onnx", "w600k_r50.onnx")):
        raise RuntimeError("얼굴 모델 두 파일을 PHOTO_MODEL_DIR/models/buffalo_l에 넣어 주세요.")
    from insightface.app import FaceAnalysis

    model = FaceAnalysis(name=audit.MODEL, root=model_dir, allowed_modules=["detection", "recognition"],
                         providers=["CPUExecutionProvider"])
    model.prepare(ctx_id=-1, det_size=audit.SIZE)
    return model


def _model(model_dir):
    with _MODEL_LOCK:
        return _load_model(model_dir)


@audit.detection
def detect(image_bytes):
    backend = os.getenv("PHOTO_AI_BACKEND", "fixture")
    if backend == "off":
        return []
    if backend == "fixture":
        return fixture_faces(image_bytes)
    if backend != "insightface":
        raise ValueError("PHOTO_AI_BACKEND는 fixture·insightface·off 중 하나여야 해요.")
    # 폰 사진은 픽셀은 누운 채 '세워서 보여 줘' 표시만 달고 와요. 화면(브라우저)이 보는 방향 그대로 세워서 찾아야
    # 누운 얼굴을 놓치지 않고, 상자 좌표도 화면 좌표와 같아져요.
    image = np.asarray(ImageOps.exif_transpose(Image.open(BytesIO(image_bytes))).convert("RGB"))[:, :, ::-1].copy()
    model = _model(os.getenv("PHOTO_MODEL_DIR", "/opt/insightface"))
    with _INFER_LOCK:
        found = model.get(image)
    return [Face(face.bbox.tolist(), float(face.det_score), face.normed_embedding.astype(float))
            for face in found if face.det_score >= DET_SCORE]
