import json
import random
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from agents.photos import quality
from agents.photos.faces import FIXTURE_DIR as root

photos = json.loads((root / "manifest.json").read_text())["photos"]
blur = [p for p in photos if p["kind"] == "blurry"]
scenes = [p["file"] for p in photos if p["kind"] in ("solo", "small_group", "group")]
rng = random.Random(0)
sources = [p["from"] for p in blur]
others = rng.sample([f for f in scenes if f not in sources], 50)
assert len(set(sources + others)) == 100

def frame(im, left, width):
    # 가상 카메라를 옆으로 옮겨 같은 장면의 두 시야를 메모리에서만 비교해요.
    data = BytesIO()
    im.crop((left, 0, left+width, im.height)).save(data, format="JPEG", quality=90)
    return data.getvalue()

def check(kind, f, other, a, b, move=0):
    distance = (quality.dhash(a) ^ quality.dhash(b)).bit_count()
    joined = {}
    for cutoff in (4, 6, 8):
        with patch.object(quality, "SIMILAR_DISTANCE", cutoff):
            joined[cutoff] = quality.similar_groups([a, b]) == [[0, 1]]
            assert joined[cutoff] == (distance <= cutoff)
    return dict(kind=kind, file=f, other=other, shift_percent=move, distance=distance, joined=joined)

rows = []
for i, (p, f, other) in enumerate(zip(blur, sources, others, strict=True)):
    a = (root / f).read_bytes()
    move = 1 + i % 5
    with Image.open(BytesIO(a)) as im:
        dx = round(im.width*move/100)
        width = im.width - dx
        rows.append(check("burst", f, f, frame(im, 0, width), frame(im, dx, width), move))
    rows.append(check("different", f, other, a, (root / other).read_bytes()))
    rows.append(check("blur", f, p["file"], a, (root / p["file"]).read_bytes()))

summary = []
for c in (4, 6, 8):
    joined = {k: sum(r["joined"][c] for r in rows if r["kind"] == k)
              for k in ("burst", "different", "blur")}
    by_shift = [sum(not r["joined"][c] for r in rows if r["shift_percent"] == n) for n in range(1, 6)]
    summary.append(dict(cutoff=c, false_join=joined["different"], missed=50-joined["burst"],
                        missed_by_shift=by_shift, blurred_missed=50-joined["blur"]))
Path(__file__).with_name("results.json").write_text(json.dumps(dict(summary=summary, rows=rows), indent=1)+"\n")
print("[TEST]", summary)
