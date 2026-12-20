"""햇님반 사진의 얼굴 특징값을 다시 뽑는다. 저장소 맨 위에서:

    PHOTO_MODEL_DIR=~/.insightface PYTHONPATH=.:apps/api python data/evaluation/photos/2026-12-14_햇님반_두_반/embed.py <방향 사진 폴더>

- sun_faces.json: 저장소의 햇님반 사진(`data/fixtures/virtual_photos/sun/`) 얼굴. 서버와 같은 `agents.photos.faces.detect`로 찾는다.
- sun_dir_shots.json: 저장소 밖 방향 사진(아이 폴더마다 10장)을 방향 생성 측정과 같은 방법(얼굴 상자 1.6배 정사각형 480px로 자른 뒤 다시 찾기)으로.
"""

import argparse
import base64
import json
import os
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np
from insightface.app import FaceAnalysis

from agents.photos.faces import FIXTURE_DIR, detect

HERE = Path(__file__).resolve().parent


def area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def pack(vec):
    return base64.b64encode(np.asarray(vec, dtype="<f2").tobytes()).decode()


def fixture_faces():
    os.environ["PHOTO_AI_BACKEND"] = "insightface"
    manifest = json.loads((FIXTURE_DIR / "sun" / "manifest.json").read_text())
    photos = {}
    for row in manifest["photos"]:
        data = (FIXTURE_DIR / row["file"]).read_bytes()
        photos[row["file"]] = {"sha256": sha256(data).hexdigest(), "faces": [
            {"box": [round(v, 1) for v in face.box], "det": round(face.det, 3), "emb": pack(face.emb)} for face in detect(data)]}
    return photos


def crop(image, box):
    h, w = image.shape[:2]
    side = min(max(box[2] - box[0], box[3] - box[1]) * 1.6, w, h)
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    x = int(min(max(cx - side / 2, 0), w - side))
    y = int(min(max(cy - side / 2, 0), h - side))
    return cv2.resize(image[y:y + int(side), x:x + int(side)], (480, 480), interpolation=cv2.INTER_AREA)


def direction_shots(folder):
    app = FaceAnalysis(name="buffalo_l", root=os.path.expanduser(os.getenv("PHOTO_MODEL_DIR", "~/.insightface")),
                       providers=["CPUExecutionProvider"], allowed_modules=["detection", "recognition"])
    app.prepare(ctx_id=-1, det_size=(640, 640))
    kids = {}
    for path in sorted(folder.glob("H5-*/*.png")):
        image = cv2.imread(str(path))
        row = {"file": path.name, "angle": path.stem}
        faces = app.get(image)
        if faces:
            faces = app.get(crop(image, max(faces, key=lambda f: area(f.bbox)).bbox))
        if faces:
            face = max(faces, key=lambda f: area(f.bbox))
            left, right, nose, lip_l, lip_r = face.kps
            eye, mouth = (left + right) / 2, (lip_l + lip_r) / 2
            row.update(emb=pack(face.normed_embedding), yaw=round(float((nose[0] - eye[0]) / np.linalg.norm(right - left)), 3),
                       pitch=round(float((nose[1] - eye[1]) / (mouth[1] - eye[1])), 3))
        kids.setdefault(path.parent.name, []).append(row)
    return kids


def main(folder):
    photos = fixture_faces()
    (HERE / "sun_faces.json").write_text(json.dumps({"model": "buffalo_l (서버 detect)", "photos": photos}, ensure_ascii=False))
    kids = direction_shots(folder)
    (HERE / "sun_dir_shots.json").write_text(json.dumps({"model": "buffalo_l", "crop": "1.6x box, 480px", "kids": kids}, ensure_ascii=False))
    print("[TEST] 햇님반 사진", len(photos), "방향 사진", sum(len(v) for v in kids.values()), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    main(parser.parse_args().folder)
