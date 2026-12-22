import inspect
import json
import random
from pathlib import Path

from agents.photos import faces
from app.core import class_photos as rules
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

root = faces.FIXTURE_DIR
manifest = json.loads((root / "manifest.json").read_text())
pool = [p["file"] for p in manifest["photos"] if p["kind"] in ("group", "small_group")]
sample = random.Random(0).sample(pool, 50)
cutoffs = (.3, .5, .7)
methods = {.5: rules.face_embedding}
src = inspect.getsource(rules.face_embedding)
assert src.count(">= 0.5") == 1
for c in (.3, .7):
    scope = vars(rules).copy()
    exec(src.replace(">= 0.5", f">= {c}"), scope)
    methods[c] = scope["face_embedding"]

# 현재 저장된 좌표에 대응하는 얼굴은 원래 특징값과의 가장 큰 코사인으로 따로 판정해요.
rows = []
for repeat in range(1, 4):
    for f in sample:
        data = (root / f).read_bytes()
        stored = faces.fixture_faces(data)
        with patch.object(faces, "_model", return_value=model):
            fresh = faces.detect(data)
        assert stored and fresh
        with patch.object(faces, "detect", return_value=fresh):
            for index, old in enumerate(stored):
                sims = [float(old.emb @ x.emb) for x in fresh]
                best = sims.index(max(sims))
                assert sims[best] > .99 and sum(v > .99 for v in sims) == 1
                record = rules.kept(dict(embedding=rules.pack(old.emb), child_id=None,
                                         decided_at=None, decided_by=None))
                assert record["embedding"] is None and not rules.erased(record)
                assert rules.erased(dict(record, decided_at=1))
                # 원래 상자와, 수평으로 폭의 10·25·40%를 옮긴 민감도 시험을 나눠요.
                for shift in (0, .1, .25, .4):
                    dx = (old.box[2] - old.box[0]) * shift
                    box = [v + dx if k in (0, 2) else v for k, v in enumerate(old.box)]
                    outcomes = {}
                    for c in cutoffs:
                        answer = methods[c](data, box)
                        outcomes[c] = "miss" if answer is None else (
                            "hit" if answer == rules.pack(fresh[best].emb) else "wrong")
                    rows.append(dict(repeat=repeat, file=f, index=index, shift=shift,
                                     cosine=sims[best], overlap=rules.overlap(box, fresh[best].box),
                                     outcomes=outcomes))

summary = []
for shift in (0, .1, .25, .4):
    for c in cutoffs:
        counts = []
        for i in (1, 2, 3):
            values = [r["outcomes"][c] for r in rows if r["repeat"] == i and r["shift"] == shift]
            counts.append({name: values.count(name) for name in ("hit", "miss", "wrong")})
        assert counts[0] == counts[1] == counts[2]
        summary.append(dict(shift=shift, cutoff=c, **counts[0]))
out = dict(weights=weights, sample=sample, summary_per_repeat=summary, rows=rows)
Path(__file__).with_name("results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1)+"\n")
print("[TEST]", summary)
