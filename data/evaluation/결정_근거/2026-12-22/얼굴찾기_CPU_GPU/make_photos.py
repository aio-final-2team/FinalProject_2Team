"""측정에 쓴 사진 두 묶음을 만들어요. 저장소의 가상 사진에서 20장을 고르고, 같은 20장을 휴대폰 사진 크기로 키워요.

python make_photos.py <만들 폴더>
"""
from concurrent.futures import ProcessPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import random
import sys

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[5] / "data/fixtures/virtual_photos"


def sample():
    rows = json.loads((ROOT / "manifest.json").read_text())["photos"]
    rng = random.Random(0)
    return [ROOT / p["file"] for kind, n in (("group", 6), ("small_group", 6), ("solo", 4), ("class_wide", 4))
            for p in rng.sample([r for r in rows if r["kind"] == kind], n)]


def enlarge(job):
    source, target = job
    data = source.read_bytes()
    image = Image.open(BytesIO(data)).convert("RGB")
    k = 4032 / max(image.size)
    image = image.resize((round(image.width * k), round(image.height * k)), Image.LANCZOS)
    noise = np.random.default_rng(len(data)).normal(0, 5, (image.height, image.width, 1)).astype(np.float32)
    image = Image.fromarray(np.clip(np.asarray(image, np.float32) + noise, 0, 255).astype(np.uint8))
    for quality in (95, 93, 91, 89, 87, 85, 82, 79, 75):  # 올리기 한도 5MB 아래로 맞춰요
        out = BytesIO()
        image.save(out, "JPEG", quality=quality)
        if out.tell() <= 4_600_000:
            break
    target.write_bytes(out.getvalue())


if __name__ == "__main__":
    base = Path(sys.argv[1])
    small, big = base / "small", base / "big"
    small.mkdir(parents=True, exist_ok=True)
    big.mkdir(exist_ok=True)
    files = sample()
    for f in files:
        (small / f.name).write_bytes(f.read_bytes())
    with ProcessPoolExecutor(3) as pool:
        list(pool.map(enlarge, [(f, big / f.name) for f in files]))
    print(len(files), "장씩 만들었어요")
