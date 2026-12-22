"""사진을 원래 크기로 풀 때와 다른 방법으로 풀 때, 정답 기준으로 나빠지는지 견줘요. 기준은 README.md에 있어요.

  PHOTO_AI_BACKEND=insightface PYTHONPATH=.:apps/api python measure.py <사진 폴더> [nvjpeg]
nvjpeg를 붙이면 GPU로 푸는 방법도 재요(nvidia-nvimgcodec과 nvJPEG가 있어야 해요)."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from math import sqrt
from pathlib import Path
import sys
from threading import local

import cv2
from insightface.utils import face_align
import numpy as np
from PIL import Image

from agents.photos import faces, quality
from agents.photos.decide import decide
from app.core import class_photos
sys.path.insert(0, str(Path(__file__).parent))
from fetch import IDS, name  # noqa: E402

PHOTOS = Path(sys.argv[1])
WAYS = ("원래 크기", "절반 크기", "절반 + 작은 얼굴은 원본") + (("GPU로 풀기",) if "nvjpeg" in sys.argv else ())
model = faces._model("/opt/insightface")
thread = local()


def bgr(image):
    return cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)


def on_gpu(data):
    from nvidia import nvimgcodec

    if not hasattr(thread, "decoder"):
        thread.decoder = nvimgcodec.Decoder(max_num_cpu_threads=1)
    params = nvimgcodec.DecodeParams(color_spec=nvimgcodec.ColorSpec.SRGB, apply_exif_orientation=True)
    return np.asarray(thread.decoder.decode(data, params=params).cpu())


def read(data, way):
    """흐림 점수와 찾은 얼굴. 절반 크기는 서비스가 쓰는 함수를 그대로 불러요."""
    if way == "절반 크기":
        return class_photos.detect(data)
    photo, times = quality.Photo(data), 1
    if way == "GPU로 풀기":
        photo.image = Image.fromarray(on_gpu(data))
    elif way != "원래 크기":
        times = 2
        photo.image.draft("RGB", tuple(side // 2 for side in photo.image.size))
    score = quality.blur_score(photo)
    found = [face for face in model.get(bgr(photo.image)) if face.det_score >= faces.DET_SCORE]
    small = [f for f in found if times == 2 and min(f.bbox[2] - f.bbox[0], f.bbox[3] - f.bbox[1]) * 2 < 224]
    if small:
        whole = bgr(Image.open(BytesIO(data)))
        for face in small:
            crop = face_align.norm_crop(whole, landmark=face.kps * 2, image_size=112)
            face.embedding = model.models["recognition"].get_feat(crop).flatten()
    return score, [faces.Face((f.bbox * times).tolist(), float(f.det_score), f.normed_embedding.astype(float)) for f in found]


def side(box):
    return min(box[2] - box[0], box[3] - box[1])


def person(full_name):
    last = full_name.split()[-1]
    return last if last in ("Fincke", "Caldwell") else full_name  # 같은 사람을 두 가지로 적은 이름


def paired(before, after):
    """두 방법이 찾은 얼굴을 겹치는 자리로 짝지어요. 한쪽만 찾은 얼굴은 짝이 None이에요."""
    rest = list(after)
    for face in before:
        match = max(rest, key=lambda other: class_photos.overlap(face[0], other[0]), default=None)
        if match is not None and class_photos.overlap(face[0], match[0]) >= 0.5:
            rest.remove(match)
        else:
            match = None
        yield face, match
    yield from ((None, face) for face in rest)


def result(face, names):
    return None if face is None or face[1] != "auto" else "정답" if face[2] in names else "틀림"


def main():
    rows = [(name(nasa_id), {person(n) for n in names}) for nasa_id, names in IDS.items()]
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda row: {way: read((PHOTOS / row[0]).read_bytes(), way) for way in WAYS}, rows))
    # 기준 얼굴: 그 사람 이름만 있고 얼굴이 하나인 사진 중 얼굴이 큰 2장. 원래 크기로 읽어서 모든 방법이 같이 써요.
    alone, gallery, used = defaultdict(list), {}, set()
    for (file, names), by_way in zip(rows, found):
        seen = by_way["원래 크기"][1]
        if len(names) == 1 and len(seen) == 1:
            alone[next(iter(names))].append((seen[0].box[0] - seen[0].box[2], file, seen[0].emb))
    for who, shots in alone.items():
        first, second = (sorted(shots, key=lambda shot: shot[:2]) + [None, None])[:2]
        if second and float(first[2] @ second[2]) >= 0.35:  # 닮지 않았으면 이름이 잘못 붙은 사진으로 보고 빼요
            gallery[who] = [first[2], second[2]]
            used |= {first[1], second[1]}
    people = list(gallery)
    decided = {way: [] for way in WAYS}
    for (file, names), by_way in zip(rows, found):
        if file not in used:
            for way in WAYS:
                score, seen = by_way[way]
                marks = decide(seen, "measure", gallery, people, people)
                decided[way].append((names, score, [(m["face"].box, m["decision"], m["child_id"]) for m in marks]))
    print("사람", len(people), "시험 사진", len(decided[WAYS[0]]))
    base = None
    for way in WAYS:
        count, small = Counter(), Counter()
        for (names, score, before), (_, other, after) in zip(decided[WAYS[0]], decided[way]):
            count["얼굴"] += len(after)
            count["흐림 판정 같음"] += (score < quality.BLUR_THRESHOLD) == (other < quality.BLUR_THRESHOLD)
            for x, y in paired(before, after):
                was, now = result(x, names), result(y, names)
                count["전체"] += 1
                count["짝"] += bool(x and y)
                count["판정 같음"] += bool(x and y) and x[1:] == y[1:]
                for kind in ("정답", "틀림"):
                    count[kind] += now == kind
                    count[kind + " 늘어남"] += now == kind != was
                    count[kind + " 줄어듦"] += was == kind != now
                if side((x or y)[0]) < 112:
                    small.update({"전체": 1, "전 정답": was == "정답", "정답": now == "정답", "전 틀림": was == "틀림",
                                  "틀림": now == "틀림", "못 찾음": y is None, "새로 찾음": x is None})
        base = base or count
        limits = {}
        for kind in ("정답", "틀림"):
            up, down = count[kind + " 늘어남"], count[kind + " 줄어듦"]
            limits[kind] = [round(100 * (up - down + k * sqrt(up + down)) / count["전체"], 2) for k in (-1.96, 1.96)]
        if way == WAYS[0]:
            verdict = "기준"
        elif count["정답"] < base["정답"] or count["틀림"] > base["틀림"] or count["얼굴"] < base["얼굴"]:
            verdict = "탈락"
        elif limits["정답"][0] <= -1 or limits["틀림"][1] >= 0.5 or count["짝"] < 500:
            verdict = "모름"
        else:
            verdict = "통과"
        print(way, verdict, dict(count), "95% 범위(%p)", limits)
        print("  짧은 변 112픽셀 미만 얼굴", dict(small))


if __name__ == "__main__":
    main()
