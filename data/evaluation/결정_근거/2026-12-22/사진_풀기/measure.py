"""사진을 풀어 얼굴 모델에 넣기 직전까지의 시간을 재요. 얼굴 찾기 시간은 들어 있지 않아요.

레포 루트에서 코어 하나로 고정해 실행해요(스레드 번짐은 코어 두 개).
    OPENBLAS_NUM_THREADS=1 taskset -c 0 python data/evaluation/결정_근거/2026-12-22/사진_풀기/measure.py decode
    OPENBLAS_NUM_THREADS=1 taskset -c 0,1 python data/evaluation/결정_근거/2026-12-22/사진_풀기/measure.py threads
"""

from io import BytesIO
import json
from pathlib import Path
from statistics import median
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
PHOTOS = HERE.parents[3] / "fixtures/virtual_photos"
PICKED = {"class_wide": (3, 5, 7, 10), "group": (2, 5, 9, 10, 15, 16),
          "small_group": (20, 26, 31, 54, 57, 62), "solo": (28, 46, 65, 75)}
ROUNDS = 5


def small():
    return {f"{kind}-{n:03}": next(PHOTOS.rglob(f"{kind}-{n:03}.jpg")).read_bytes() for kind, ns in PICKED.items() for n in ns}


def phone(data, seed):
    """긴 변 4032픽셀로 키우고 약한 잡음을 넣어 폰 사진만 한 파일(3~5MB)로 만들어요."""
    image = Image.open(BytesIO(data)).convert("RGB")
    scale = 4032 / max(image.size)
    pixels = np.asarray(image.resize([round(side * scale) for side in image.size], Image.LANCZOS)).astype(np.int16)
    pixels += np.random.default_rng(seed).normal(0, 5, (*pixels.shape[:2], 1)).astype(np.int16)
    output = BytesIO()
    Image.fromarray(pixels.clip(0, 255).astype(np.uint8)).save(output, "JPEG", quality=95)
    return output.getvalue()


def before(pixels):
    return pixels[:, :, ::-1].copy()


def after(pixels):
    return cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR)


def timed(data, flip):
    start = time.perf_counter()
    pixels = np.asarray(ImageOps.exif_transpose(Image.open(BytesIO(data))).convert("RGB"))
    middle = time.perf_counter()
    result = flip(pixels)
    end = time.perf_counter()
    return result, (end - start) * 1000, (end - middle) * 1000


def decode(photos):
    cv2.setNumThreads(1)
    rows, different = [], 0
    for size, group in photos.items():
        for round_no in range(ROUNDS):
            for index, (name, data) in enumerate(group.items()):
                order = [("before", before), ("after", after)]
                if (round_no + index) % 2:  # 먼저 재는 쪽이 늘 같지 않게 번갈아요.
                    order.reverse()
                made = {}
                for label, flip in order:
                    made[label], total, flipped = timed(data, flip)
                    rows.append(dict(size=size, photo=name, round=round_no, way=label,
                                     total_ms=round(total, 2), flip_ms=round(flipped, 2)))
                different += int((made["before"] != made["after"]).sum())
    summary = {size: {way: {key: round(median(r[key] for r in rows if r["size"] == size and r["way"] == way), 1)
                            for key in ("total_ms", "flip_ms")} for way in ("before", "after")} for size in photos}
    return dict(photos=len(next(iter(photos.values()))), rounds=ROUNDS, different_values=different,
                mean_mb={size: round(sum(map(len, group.values())) / len(group) / 1e6, 2) for size, group in photos.items()},
                median=summary, rows=rows)


def threads(photos):
    data = next(iter(photos["phone"].values()))
    pixels = np.asarray(Image.open(BytesIO(data)).convert("RGB"))
    jobs = {"색 순서 바꾸기": lambda: after(pixels), "얼굴 모델 입력 크기로 줄이기": lambda: cv2.resize(pixels, (640, 427))}
    rows = []
    for setting in ("기본", "1"):
        if setting == "1":
            cv2.setNumThreads(1)
        for name, job in jobs.items():
            job()
            wall, cpu = time.perf_counter(), time.process_time()
            for _ in range(100):
                job()
            wall, cpu = time.perf_counter() - wall, time.process_time() - cpu
            rows.append(dict(setting=setting, threads=cv2.getNumThreads(), job=name,
                             wall_ms=round(wall * 10, 2), cpu_ms=round(cpu * 10, 2)))
    return rows


if __name__ == "__main__":
    originals = small()
    sizes = {"small": originals, "phone": {name: phone(data, i) for i, (name, data) in enumerate(originals.items())}}
    if sys.argv[1] == "decode":
        result = decode(sizes)
        print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False))
    else:
        result = threads(sizes)
        print(json.dumps(result, ensure_ascii=False))
    (HERE / f"{sys.argv[1]}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
