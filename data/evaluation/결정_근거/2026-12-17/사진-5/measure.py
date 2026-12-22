from time import perf_counter
from statistics import median
from agents.photos.decide import decide
import json
import random
from pathlib import Path

from agents.photos import faces, org_model
from agents.photos.faces import FIXTURE_DIR as root

# A agents/photos/eval_faces.py의 분할과 확인 독사진 0장 조건
manifest = json.loads((root / "manifest.json").read_text())
keys = [child["key"] for child in manifest["children"]]
photos = {p["file"]: p for p in manifest["photos"]}
fixed = {f: faces.fixture_faces((root / f).read_bytes()) for f in photos}
rng, held = random.Random(0), set()
for key in keys:
    pool = [f for f, p in photos.items() if p["kind"] == "solo"
            and p["children"][0]["key"] == key and len(fixed[f]) == 1]
    held.update(rng.sample(pool, min(4, len(pool))))
test = [f for f, p in photos.items()
        if p["kind"] in ("solo", "small_group", "group", "blurry", "unknown_kids", "no_face")
        and f not in held and p.get("from") not in held]
gallery = {key: [max(fixed[f], key=lambda x: (x.box[2]-x.box[0])*(x.box[3]-x.box[1])).emb
                 for f in (f"faces/{key}_front.jpg", f"faces/{key}_side.jpg") if fixed[f]] for key in keys}
truth = {f: {c["key"] for c in photos[f]["children"]} for f in test}
assert len(test) == 133 and len(keys) == 21 and sum(map(len, truth.values())) == 274

from contextlib import redirect_stdout
from hashlib import sha256
import io
import os
from unittest.mock import patch
from data.evaluation.photos.measure_photo_cost import local_model

folder = Path(os.environ["PHOTO_MODEL_DIR"])
weights = {p.name: sha256(p.read_bytes()).hexdigest() for p in (folder / "models/buffalo_l").glob("*.onnx")}
assert set(weights) == {"det_10g.onnx", "w600k_r50.onnx"}
os.environ["PHOTO_AI_BACKEND"] = "insightface"
with redirect_stdout(io.StringIO()):
    model = local_model(str(folder), "buffalo_l")

# 검출 단계는 모든 조합에 공통이에요. 제품은 특징 추출까지 끝낸 뒤 점수로 걸러요.
raw = {}
with patch.object(faces, "_model", return_value=model), patch.object(faces, "DET_SCORE", 0.5):
    start = perf_counter()
    for f in test:
        raw[f] = faces.detect((root / f).read_bytes())
    detect_seconds = round(perf_counter() - start, 4)
assert any(0.5 <= x.det < 0.6 for rows in raw.values() for x in rows)

def run(det, steps, repeat):
    org_model.forget("sample")
    # get_model 안의 유일한 range(2000)만 조절해요.
    def iterations(n):
        assert n == 2000
        return range(steps)
    with patch.object(org_model, "range", iterations, create=True):
        start = perf_counter()
        fitted = org_model.get_model("sample", gallery)
        train = perf_counter() - start
        assert org_model.get_model("sample", gallery) is fitted
        records = {}
        for f in test:
            found = [x for x in raw[f] if x.det >= det]
            tags = {x["child_id"] for x in decide(found, "sample", gallery, keys, keys) if x["decision"] == "auto"}
            records[f] = dict(detected=len(found), tags=sorted(tags), missed=sorted(truth[f]-tags),
                              wrong=sorted(tags-truth[f]))
        elapsed = perf_counter() - start
    return dict(det=det, steps=steps, repeat=repeat, train_ms=round(train*1000, 2),
                total_ms=round(elapsed*1000, 2), photos=records)

conditions = [(d, n) for d in (.5, .6, .7) for n in (1000, 2000)]
runs = []
for i in range(3):
    order = conditions.copy()
    random.Random(i).shuffle(order)
    runs.extend(run(d, n, i+1) for d, n in order)
summary = []
for d, n in conditions:
    group = [r for r in runs if (r["det"], r["steps"]) == (d, n)]
    rows = group[0]["photos"]
    assert len(group) == 3 and all(r["photos"] == rows for r in group)
    summary.append(dict(det=d, steps=n, detected=sum(p["detected"] for p in rows.values()),
                        missed=sum(len(p["missed"]) for p in rows.values()),
                        wrong=sum(len(p["wrong"]) for p in rows.values()),
                        tags=sum(len(p["tags"]) for p in rows.values()),
                        train_ms=median(r["train_ms"] for r in group),
                        total_ms=median(r["total_ms"] for r in group)))
out = dict(weights=weights, detect_seconds=detect_seconds, summary=summary,
           inputs={f: dict(truth=sorted(truth[f]), scores=[x.det for x in raw[f]]) for f in test}, runs=runs)
Path(__file__).with_name("results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1)+"\n")
print("[TEST]", detect_seconds, summary)
