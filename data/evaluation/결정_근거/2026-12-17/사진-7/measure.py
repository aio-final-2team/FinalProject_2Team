import inspect
from agents.photos import decide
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

def measure(cosine, limit):
    src = inspect.getsource(decide.decide)
    assert src.count("candidates[:3]") == 1
    scope = dict(vars(decide), AMBIGUOUS_COSINE=cosine)
    exec(src.replace("candidates[:3]", f"candidates[:{limit}]"), scope)
    classify = decide.decide if (cosine, limit) == (.25, 3) else scope["decide"]
    rows = {}
    for f in test:
        result = classify(fixed[f], "sample", gallery, keys, keys)
        auto = {r["child_id"] for r in result if r["decision"] == "auto"}
        pending = [[c["child_id"] for c in r["candidates"]] for r in result if r["decision"] == "ambiguous"]
        missing = truth[f] - auto
        included = missing.intersection(k for row in pending for k in row)
        # 한 얼굴에 여러 정답이 들어가는 경우를 따로 세요.
        unique = len(missing) == len(pending) == 1 and len(fixed[f]) == len(truth[f]) and auto <= truth[f]
        rows[f] = dict(truth=sorted(truth[f]), auto=sorted(auto), pending=pending, missing=sorted(missing),
                       included=sorted(included), single=unique)
    def count(field):
        return sum(len(r[field]) for r in rows.values())
    assert count("missing") == 107 and count("auto") == 168
    row = dict(cosine=cosine, limit=limit, included=count("included"), missing=count("missing"),
               percent=round(100*count("included")/count("missing"), 1), reviews=count("pending"),
               candidates=sum(len(p) for r in rows.values() for p in r["pending"]),
               outside=sum(len(r["pending"]) for r in rows.values() if not r["truth"]),
               single=sum(r["single"] for r in rows.values()),
               single_hit=sum(len(r["included"]) for r in rows.values() if r["single"]))
    return dict(summary=row, photos=rows)

runs = [measure(c, k) for c in (.2, .25, .3) for k in (1, 3, 5)]
Path(__file__).with_name("results.json").write_text(json.dumps(runs, ensure_ascii=False, indent=1)+"\n")
print("[TEST]", [r["summary"] for r in runs])
