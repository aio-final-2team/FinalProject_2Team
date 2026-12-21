"""아이마다 영상 속 고개를 얼마나 돌렸는지와, 등록 사진(전부)을 더했을 때 장면에서 찾은 수가 어떻게 바뀌었는지 본다.

    PYTHONPATH=.:apps/api python data/evaluation/photos/2026-12-14_얼굴_등록_영상/per_child.py
"""
import contextlib
import io
import runpy
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
with contextlib.redirect_stdout(io.StringIO()):
    g = runpy.run_path(str(HERE / "measure_enroll.py"))
decide, faces, photos, test, keys, refs, E, shots = (g[k] for k in ("decide", "faces", "photos", "test", "keys", "refs", "E", "shots"))


def per_child(name, gallery):
    hit, total = Counter(), Counter()
    for f in test:
        p = photos[f]
        if p["kind"] not in ("solo", "small_group", "group"):
            continue
        tags = {r["child_id"] for r in decide(faces[f], "per-" + name, gallery, keys, keys) if r["decision"] == "auto"}
        for c in p["children"]:
            total[c["key"]] += 1
            hit[c["key"]] += c["key"] in tags
    return hit, total


before, total = per_child("A", {k: refs[k] for k in keys})
after, _ = per_child("F", {k: refs[k] + E(k, "center", "small", "large") for k in keys})
rows = sorted((max([r["mag"] for r in shots[k]["shots"] if r["slot"] != "center"] or [0]), k) for k in keys)
for mag, k in rows:
    print(f"[TEST] {k:12} 가장 크게 돌림 {mag:.2f}  장면 {total[k]:2}  기준 2장 {before[k]:2} → 등록 더함 {after[k]:2} ({after[k] - before[k]:+d})")
for name, group in (("덜 돌림(0.55 미만)", [k for m, k in rows if m < 0.55]), ("잘 돌림(0.55 이상)", [k for m, k in rows if m >= 0.55])):
    print(f"[TEST] {name} {len(group)}명: {sum(before[k] for k in group)} → {sum(after[k] for k in group)} / {sum(total[k] for k in group)}")
