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
from PIL import Image

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "virtual_photos"
DET_SCORE = 0.6
_MODEL_LOCK = Lock()


@dataclass
class Face:
    box: list[float]
    det: float
    emb: np.ndarray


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
    folder = Path(model_dir).expanduser() / "models" / "buffalo_l"
    if not all((folder / name).is_file() for name in ("det_10g.onnx", "w600k_r50.onnx")):
        raise RuntimeError("얼굴 모델 두 파일을 PHOTO_MODEL_DIR/models/buffalo_l에 넣어 주세요.")
    from insightface.app import FaceAnalysis

    model = FaceAnalysis(name="buffalo_l", root=model_dir, allowed_modules=["detection", "recognition"],
                         providers=["CPUExecutionProvider"])
    model.prepare(ctx_id=-1, det_size=(640, 640))
    return model


def _model(model_dir):
    with _MODEL_LOCK:
        return _load_model(model_dir)


def detect(image_bytes):
    backend = os.getenv("PHOTO_AI_BACKEND", "fixture")
    if backend == "off":
        return []
    if backend == "fixture":
        return fixture_faces(image_bytes)
    if backend != "insightface":
        raise ValueError("PHOTO_AI_BACKEND는 fixture·insightface·off 중 하나여야 해요.")
    image = np.asarray(Image.open(BytesIO(image_bytes)).convert("RGB"))[:, :, ::-1].copy()
    return [Face(face.bbox.tolist(), float(face.det_score), face.normed_embedding.astype(float))
            for face in _model(os.getenv("PHOTO_MODEL_DIR", "/opt/insightface")).get(image)
            if face.det_score >= DET_SCORE]
