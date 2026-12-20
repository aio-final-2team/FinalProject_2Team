"""저장소 밖의 방향·변형·명단 밖 사진에서 등록용 특징값 세 묶음을 다시 뽑는다."""

import argparse
import base64
import json
from pathlib import Path

import cv2
import numpy as np
from insightface.app import FaceAnalysis

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[2] / "fixtures" / "virtual_photos"


def area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def decode(encoded):
    return np.frombuffer(base64.b64decode(encoded), dtype="<f2").astype(float)


def references():
    photos = json.loads((FIXTURES / "face_embeddings.json").read_text())["photos"]
    by_file = {v["file"]: v["faces"] for v in photos.values()}

    def reference(name):
        face = max(by_file[name], key=lambda row: area(row["box"]))
        vec = decode(face["emb"])
        return vec / np.linalg.norm(vec)

    keys = sorted(p.stem.removesuffix("_front") for p in (FIXTURES / "faces").glob("*_front.jpg"))
    return {k: [reference(f"faces/{k}_{view}.jpg") for view in ("front", "side")] for k in keys}


def crop(image, box):
    h, w = image.shape[:2]
    side = min(max(box[2] - box[0], box[3] - box[1]) * 1.6, w, h)
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    x = int(min(max(cx - side / 2, 0), w - side))
    y = int(min(max(cy - side / 2, 0), h - side))
    return cv2.resize(image[y:y + int(side), x:x + int(side)], (480, 480), interpolation=cv2.INTER_AREA)


def extract(app, path, refs):
    key = path.parent.name
    background = key == "_bg"
    variant = path.stem.startswith("var_")
    image = cv2.imread(str(path))
    faces = app.get(image)
    row = {"kid": key} if background else {}
    row.update(file=path.name, angle=path.stem, faces=len(faces))
    if not faces:
        return row
    box = max(faces, key=lambda face: area(face.bbox)).bbox
    if variant or background:
        row["face_px"] = int(max(box[2] - box[0], box[3] - box[1]))
    faces = app.get(crop(image, box))
    if not faces:
        return row
    face = max(faces, key=lambda face: area(face.bbox))
    vec = face.normed_embedding
    row["emb"] = base64.b64encode(vec.astype("<f2").tobytes()).decode()
    if background:
        return row
    if variant:
        # 원래 변형 측정에서는 저장한 float16을 다시 읽어 비교했다.
        vec = decode(row["emb"])
    scores = {k: max(float(vec @ ref) for ref in pair) for k, pair in refs.items()}
    if not variant:
        left, right, nose, lip_l, lip_r = face.kps
        eye, mouth = (left + right) / 2, (lip_l + lip_r) / 2
        row.update(yaw=round(float((nose[0] - eye[0]) / np.linalg.norm(right - left)), 3),
                   pitch=round(float((nose[1] - eye[1]) / (mouth[1] - eye[1])), 3),
                   own=round(scores[key], 3))
    row["front"] = round(float(vec @ refs[key][0]), 3)
    row["rank"] = sorted(scores, key=scores.get, reverse=True).index(key) + 1
    if not variant:
        row["other"] = round(max(v for k, v in scores.items() if k != key), 3)
    return row


def main(folder):
    refs = references()
    files = {k: sorted((folder / k).glob("*.png")) for k in refs}
    bg = [folder / "_bg" / f"bg{i:02d}.png" for i in range(40)]
    if not all(p.is_file() for p in bg) or any(
        len(paths) != 15 or sum(p.stem.startswith("var_") for p in paths) != 5 for paths in files.values()
    ):
        raise ValueError("아이마다 방향 10장·변형 5장과 _bg/bg00.png부터 bg39.png까지가 필요하다.")
    root = Path.home() / ".insightface"
    model = root / "models" / "buffalo_l"
    if not all((model / name).is_file() for name in ("det_10g.onnx", "w600k_r50.onnx")):
        raise FileNotFoundError("buffalo_l의 얼굴 찾기·특징값 모델을 먼저 준비한다.")
    app = FaceAnalysis(name="buffalo_l", root=str(root), providers=["CPUExecutionProvider"],
                       allowed_modules=["detection", "recognition"])
    app.prepare(ctx_id=-1, det_size=(640, 640))
    angles, variants = {}, {}
    for key, paths in files.items():
        angles[key], variants[key] = [], []
        for path in paths:
            target = variants if path.stem.startswith("var_") else angles
            target[key].append(extract(app, path, refs))
        print("[TEST]", key, "방향", len(angles[key]), "변형", len(variants[key]), flush=True)
    datasets = {
        "gen_shots.json": {"model": "buffalo_l", "crop": "1.6x box, 480px", "kids": angles},
        "gen_var_shots.json": {"kids": variants},
        "gen_bg_shots.json": {"rows": [extract(app, p, refs) for p in bg]},
    }
    for name, data in datasets.items():
        (HERE / name).write_text(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    main(parser.parse_args().folder)
