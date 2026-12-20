"""햇님반 장면 검사 기준(코사인 0.45)을 정할 때 본 숫자를 다시 계산한다. 검사 모델 = InsightFace antelopev2(glintr100).
판정 모델(buffalo_l)과 다른 모델이다. 저장소 맨 위에서:

    python data/evaluation/photos/2026-12-14_햇님반_두_반/make/qa_calibration.py

1. 별빛반 2~3명·4~6명 장면(11/24에 AWS Rekognition 95 이상으로 통과한 사진) 앞 40장에서, 아이마다 기준 정면과
   짝지은 얼굴의 코사인(같은 아이)과 장면 밖 다른 아이 기준 정면과의 코사인(다른 아이).
2. 햇님반 새 19명 정면끼리의 코사인.
3. 참고: InsightFace 패키지 예시 단체 사진 t1.jpg(어른 6명)에서 다른 사람끼리 코사인 — 판정 모델 buffalo_l로.
"""

import itertools
import json
from itertools import permutations
from pathlib import Path

import cv2
import insightface
import numpy as np
from insightface.app import FaceAnalysis

ROOT = Path(__file__).resolve().parents[5]
VP = ROOT / "data" / "fixtures" / "virtual_photos"


def model(name):
    app = FaceAnalysis(name=name, allowed_modules=["detection", "recognition"], providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=(640, 640))
    return app


def faces(app, path):
    return [f for f in app.get(cv2.imread(str(path))) if f.det_score >= 0.6]


def biggest(found):
    return max(found, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])).normed_embedding


def main():
    glint = model("antelopev2")
    star = json.loads((VP / "manifest.json").read_text())["photos"]
    keys = {c["key"] for p in star for c in p["children"]}
    ref = {k: biggest(faces(glint, VP / f"faces/{k}_front.jpg")) for k in keys}
    same, other = [], []
    for photo in [p for p in star if p["kind"] in ("small_group", "group")][:40]:
        ks = [c["key"] for c in photo["children"]]
        found = faces(glint, VP / photo["file"])
        if len(found) != len(ks):
            continue
        sims = np.stack([ref[k] for k in ks]) @ np.stack([f.normed_embedding for f in found]).T
        best = max(permutations(range(len(ks))), key=lambda q: sum(sims[i, q[i]] for i in range(len(ks))))
        same += [float(sims[i, best[i]]) for i in range(len(ks))]
        other += [float(ref[o] @ found[best[i]].normed_embedding) for i, k in enumerate(ks) for o in ref if o not in ks]
    same, other = np.array(same), np.array(other)
    print(
        f"[TEST] 별빛반 통과 장면 같은 아이 {len(same)}개: 최소 {same.min():.3f} 하위5% {np.percentile(same, 5):.3f} 중앙 {np.median(same):.3f}"
    )
    print(
        f"[TEST] 별빛반 통과 장면 다른 아이 {len(other)}개: 중앙 {np.median(other):.3f} 상위5% {np.percentile(other, 95):.3f} 최대 {other.max():.3f}"
    )
    sun = json.loads((VP / "sun" / "manifest.json").read_text())["children"]
    new = {c["key"]: biggest(faces(glint, VP / f"sun/faces/{c['key']}_front.jpg")) for c in sun}
    pairs = np.array([float(new[a] @ new[b]) for a, b in itertools.combinations(sorted(new), 2)])
    print(f"[TEST] 햇님반 새 19명 정면끼리(glintr100): 평균 {pairs.mean():.3f} 최대 {pairs.max():.3f}")
    buffalo = model("buffalo_l")
    adults = [
        f.normed_embedding for f in faces(buffalo, Path(insightface.__file__).parent / "data" / "images" / "t1.jpg")
    ]
    c = np.array([float(a @ b) for a, b in itertools.combinations(adults, 2)])
    print(
        f"[TEST] 참고: 어른 단체 사진 t1.jpg {len(adults)}명(buffalo_l) 다른 사람끼리: 평균 {c.mean():.3f} 최대 {c.max():.3f} 0.3 넘음 {(c > 0.3).sum()}/{len(c)}"
    )


if __name__ == "__main__":
    main()
