"""저장소의 가상 사진만 읽어 고정값을 다시 만들어요. 모델은 미리 준비해요."""

import base64
from hashlib import sha256
import json
import os

import numpy as np
from PIL import Image

from agents.photos.faces import FIXTURE_DIR, detect, fixture_manifest


MODEL = "insightface buffalo_l (det_10g + w600k_r50), det_size 640, det_score>=0.6"


def main():
    os.environ["PHOTO_AI_BACKEND"] = "insightface"
    manifest = fixture_manifest()
    files = [(FIXTURE_DIR / row["file"], row["file"]) for row in manifest["photos"] if row["kind"] != "class_wide"]
    profiles = FIXTURE_DIR.parent / "kg-demo-01" / "profile_photos"
    files += [(path, f"profile_photos/{path.name}") for path in sorted(profiles.glob("*.jpg"))]
    target = FIXTURE_DIR / "face_embeddings.json"
    previous = json.loads(target.read_text()) if target.is_file() else {}
    cached = previous["photos"] if previous.get("model") == MODEL else {}
    photos = {}
    for path, name in files:
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        # 같은 모델과 같은 사진은 실행 환경에 따른 반올림 차이도 생기지 않게 기존 값을 유지해요.
        if digest in cached and cached[digest]["file"] == name:
            photos[digest] = cached[digest]
            continue
        rows = [{"box": [round(value, 1) for value in face.box], "det": round(face.det, 3),
                 "emb": base64.b64encode(np.asarray(face.emb, dtype="<f2").tobytes()).decode()}
                for face in detect(data)]
        with Image.open(path) as image:
            photos[digest] = {"file": name, "size": list(image.size), "faces": rows}
    target.write_text(json.dumps({"model": MODEL, "photos": photos}, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
