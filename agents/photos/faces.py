"""사진은 서버 안에서만 읽어요. 시험은 사진 해시로 고정값을 찾아요."""

import base64
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import Lock, Semaphore

import numpy as np
from PIL import Image, ImageOps

from agents.photos import audit
from agents.photos.quality import Photo

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "virtual_photos"
DET_SCORE = 0.6
# 긴 변이 이보다 큰 사진은 절반 크기로 풀어요. 얼굴 모델은 어차피 640픽셀로 줄여서 봐요. 0이면 늘 원래 크기로 풀어요.
# 측정: data/evaluation/photos/2026-12-23_절반_크기_풀기/README.md
HALF_OVER = max(0, int(os.getenv("PHOTO_HALF_OVER", "2560")))
_MODEL_LOCK = Lock()
# 한 모델을 코어 수보다 많이 동시에 돌리면 CPU를 서로 뺏어 다 같이 느려져요. 한 번에 돌릴 사진 수를 서버에 맞춰 정해요.
_INFER_SLOTS = Semaphore(max(1, int(os.getenv("PHOTO_INFER_CONCURRENCY", "1"))))
# 사진 한 장에 쓸 스레드 수예요. 0이면 onnxruntime 기본(물리 코어 수)인데, 이 값은 컨테이너 cpus 한도를 몰라요.
_INFER_THREADS = max(0, int(os.getenv("PHOTO_INFER_THREADS", "0")))
# 얼굴 모델을 돌릴 곳이에요. GPU 서버의 일꾼(infra/gpu-worker)만 cuda로 둬요.
_PROVIDER = {"cpu": "CPUExecutionProvider", "cuda": "CUDAExecutionProvider"}[os.getenv("PHOTO_INFER_DEVICE") or "cpu"]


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


@lru_cache(maxsize=2)
def _load_model(model_dir, detection_only=False):
    # 빠진 가중치를 실행 중에 내려받지 않아요. 빌드할 때 두 파일을 준비해요.
    folder = Path(model_dir).expanduser() / "models" / audit.MODEL
    if not all((folder / name).is_file() for name in (("det_10g.onnx",) if detection_only else ("det_10g.onnx", "w600k_r50.onnx"))):
        raise RuntimeError("얼굴 모델 두 파일을 PHOTO_MODEL_DIR/models/buffalo_l에 넣어 주세요.")
    if detection_only:
        from insightface.model_zoo import get_model
        from onnxruntime import SessionOptions
        options = SessionOptions()
        options.intra_op_num_threads = _INFER_THREADS or 1
        detector = get_model(str(folder / "det_10g.onnx"), providers=["CPUExecutionProvider"], sess_options=options)
        detector.prepare(ctx_id=-1, input_size=audit.SIZE, det_thresh=0.5)
        return detector
    from insightface.app import FaceAnalysis

    model = FaceAnalysis(name=audit.MODEL, root=model_dir, allowed_modules=["detection"] if detection_only else ["detection", "recognition"],
                         providers=["CPUExecutionProvider"])
    model.prepare(ctx_id=-1, det_size=audit.SIZE)
    cuda = _PROVIDER == "CUDAExecutionProvider"
    if _INFER_THREADS or cuda:
        # insightface 0.7.3은 sess_options를 알리지 않고 버려요. 스레드 수를 정한 세션으로 바꿔 끼워야 실제로 적용돼요.
        from onnxruntime import InferenceSession, SessionOptions

        options = SessionOptions()
        options.intra_op_num_threads = _INFER_THREADS
        for name, part in model.models.items():
            part.session = InferenceSession(part.model_file, options, providers=[_PROVIDER])
            # onnxruntime은 GPU를 못 쓰면 알리지 않고 CPU로 돌아요. 느린 채로 GPU 서버 값만 나가지 않게 멈춰요.
            if cuda and _PROVIDER not in part.session.get_providers():
                raise RuntimeError("GPU로 얼굴 모델을 열지 못했어요.")
            if cuda:
                # GPU는 처음 한 번 돌릴 때 준비가 길어요. 빈 그림으로 미리 돌려서 첫 사진들이 기다리지 않게 해요.
                size = audit.SIZE if name == "detection" else (112, 112)
                part.session.run(None, {part.session.get_inputs()[0].name: np.zeros((1, 3, *size), "float32")})
    return model


def _model(model_dir, detection_only=False):
    with _MODEL_LOCK:
        return _load_model(model_dir, True) if detection_only else _load_model(model_dir)


def real():
    return os.getenv("PHOTO_AI_BACKEND", "fixture") == "insightface"


def big(photo):
    """정리할 때 절반 크기로 푸는 큰 사진인지예요."""
    return 0 < HALF_OVER < max(photo.image.size)


def decode(photo, *, half=False):
    """큰 사진은 풀어서 옮겨 담는 데 시간이 가장 많이 들어요. 보통 JPEG는 얼굴 모델이 받는 배열로 한 번에 풀고,
    흐림 점수에 쓸 그림도 거기서 만들어요. 픽셀 값은 Pillow로 푼 것과 같아요. 다른 사진은 Pillow가 풀어요.
    half면 절반 크기로 풀어 시간을 더 줄여요. 기준 얼굴을 등록할 때는 쓰지 않아요."""
    header = photo.image
    if header.format != "JPEG" or header.mode != "RGB" or not photo.endswith(b"\xff\xd9"):
        return  # 끝이 잘린 사진은 Pillow가 오류로 알려 줘요
    import cv2

    cv2.setNumThreads(1)
    turns = {1: None, 3: cv2.ROTATE_180, 6: cv2.ROTATE_90_CLOCKWISE, 8: cv2.ROTATE_90_COUNTERCLOCKWISE}
    turn = header.getexif().get(0x0112, 1)
    times = 2 if half else 1
    pixels = cv2.imdecode(np.frombuffer(photo, np.uint8), cv2.IMREAD_IGNORE_ORIENTATION
                          | (cv2.IMREAD_REDUCED_COLOR_2 if times == 2 else cv2.IMREAD_COLOR))
    width, height = (-(-side // times) for side in header.size)
    if turn not in turns or pixels is None or pixels.shape != (height, width, 3):
        return
    photo.times = times
    photo.image = Image.frombuffer("RGB", (width, height), pixels, "raw", "BGR", 0, 1)
    photo.pixels = pixels if turns[turn] is None else cv2.rotate(pixels, turns[turn])


@audit.detection
def detect(image_bytes):
    backend = os.getenv("PHOTO_AI_BACKEND", "fixture")
    if backend == "off":
        return []
    if backend == "fixture":
        return fixture_faces(image_bytes)
    if backend != "insightface":
        raise ValueError("PHOTO_AI_BACKEND는 fixture·insightface·off 중 하나여야 해요.")
    import cv2  # 얼굴 모델과 함께 설치돼요. fixture·off는 cv2 없이 돌아요.

    cv2.setNumThreads(1)  # 그냥 두면 큰 사진은 보이는 코어 전부로 나눠 돌려 스레드 설정을 넘어요. 프로세스 전체에 걸려요.
    photo = image_bytes if isinstance(image_bytes, Photo) else Photo(image_bytes)
    # 폰 사진은 픽셀은 누운 채 '세워서 보여 줘' 표시만 달고 와요. 화면(브라우저)이 보는 방향 그대로 세워서 찾아야
    # 누운 얼굴을 놓치지 않고, 상자 좌표도 화면 좌표와 같아져요.
    if photo.pixels is None:
        decode(photo)
    image = photo.pixels if photo.pixels is not None else cv2.cvtColor(
        np.asarray(ImageOps.exif_transpose(photo.image).convert("RGB")), cv2.COLOR_RGB2BGR)
    model = _model(os.getenv("PHOTO_MODEL_DIR", "/opt/insightface"))
    with _INFER_SLOTS:
        found = model.get(image)
    return [Face((face.bbox * photo.times).tolist(), float(face.det_score), face.normed_embedding.astype(float))
            for face in found if face.det_score >= DET_SCORE]


def boxes(image):
    """쪽 그림은 식별 특징 없이 검출 모델만 읽고, 0.5부터 얼굴 자리로 봐요."""
    model = _model(os.getenv("PHOTO_MODEL_DIR", "/opt/insightface"), detection_only=True)
    with _INFER_SLOTS:
        found, _ = model.detect(np.asarray(image)[:, :, ::-1], max_num=0, metric="default")
    return [box[:4] for box in found if box[4] >= 0.5]
