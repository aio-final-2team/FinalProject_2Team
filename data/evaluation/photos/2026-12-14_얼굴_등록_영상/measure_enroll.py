"""고개 돌리기 영상에서 고른 등록 사진을 기준 얼굴에 더하면 반 사진에서 아이를 더 잘 찾는지 잰다.

11월 30일 평가(`agents.photos.eval_faces.evaluate`)와 같은 시험 사진 133장, 같은 판정(`decide`: 원별 분류기 + 자동 문턱)을 쓴다.
아이마다 넣는 사진만 바꾼다. 등록 사진은 enroll_shots.json(이 폴더)에서 읽는다.

    PYTHONPATH=.:apps/api python data/evaluation/photos/2026-12-14_얼굴_등록_영상/measure_enroll.py
"""
import base64
import json
import random
from pathlib import Path

import numpy as np

from agents.photos.decide import decide
from agents.photos.faces import FIXTURE_DIR, fixture_faces

HERE = Path(__file__).resolve().parent
OUTLIER = 0.3  # 정면 평균과 코사인이 이보다 낮은 등록 사진은 뺀다(다른 사람·깨진 장면 거르기)

manifest = json.loads((FIXTURE_DIR / "manifest.json").read_text())
keys = [c["key"] for c in manifest["children"]]
photos = {p["file"]: p for p in manifest["photos"]}
faces = {f: fixture_faces((FIXTURE_DIR / f).read_bytes()) for f in photos}
rng, train = random.Random(0), {}
for key in keys:
    solos = [f for f, p in photos.items() if p["kind"] == "solo" and p["children"][0]["key"] == key and len(faces[f]) == 1]
    train[key] = rng.sample(solos, min(4, len(solos)))
held = {f for rows in train.values() for f in rows}
test = [f for f, p in photos.items() if p["kind"] in ("solo", "small_group", "group", "blurry", "unknown_kids", "no_face")
        and f not in held and p.get("from") not in held]
def area(x):
    return (x.box[2] - x.box[0]) * (x.box[3] - x.box[1])


refs = {k: [max(faces[f], key=area).emb for f in (f"faces/{k}_front.jpg", f"faces/{k}_side.jpg") if faces[f]] for k in keys}
confirmed = {k: [faces[f][0].emb for f in train[k]] for k in keys}

shots = json.loads((HERE / "enroll_shots.json").read_text())["kids"]
enroll, proto, kept = {}, {}, {}
for k in keys:
    rows = [r for r in shots[k]["shots"] if "emb" in r]
    emb = {r["file"]: np.frombuffer(base64.b64decode(r["emb"]), dtype="<f2").astype(float) for r in rows}
    center = np.mean([emb[r["file"]] for r in rows if r["slot"] == "center"], axis=0)
    center /= np.linalg.norm(center)
    good = [r for r in rows if float(emb[r["file"]] @ center) >= OUTLIER]
    kept[k] = f"{len(good)}/{len(shots[k]['shots'])}"
    enroll[k] = {"center": [emb[r["file"]] for r in good if r["slot"] == "center"],
                 "small": [emb[r["file"]] for r in good if r["slot"].endswith(":0")],
                 "large": [emb[r["file"]] for r in good if r["slot"].endswith(":1")]}
    # 방향별 평균: 정면 1개 + 12칸을 위·오른쪽·아래·왼쪽 넷으로 묶은 평균(작게·크게 함께)
    groups = {}
    for r in good:
        g = "center" if r["slot"] == "center" else str(((int(r["slot"].split(":")[0]) + 1) % 12) // 3)
        groups.setdefault(g, []).append(emb[r["file"]])
    proto[k] = [np.mean(v, axis=0) / np.linalg.norm(np.mean(v, axis=0)) for v in groups.values()]


def run(name, gallery):
    t = dict.fromkeys(("scene_hit", "scene_total", "blur_hit", "blur_total", "wrong", "tags", "unknown_tags"), 0)
    for f in test:
        p = photos[f]
        truth = {c["key"] for c in p["children"]}
        tags = {r["child_id"] for r in decide(faces[f], "enroll-" + name, gallery, keys, keys) if r["decision"] == "auto"}
        g = "scene" if p["kind"] in ("solo", "small_group", "group") else "blur"
        if p["kind"] in ("solo", "small_group", "group", "blurry"):
            t[f"{g}_hit"] += len(tags & truth)
            t[f"{g}_total"] += len(truth)
        t["wrong"] += len(tags - truth)
        t["tags"] += len(tags)
        t["unknown_tags"] += len(tags) if p["kind"] == "unknown_kids" else 0
    row = {"name": name, "per_child": round(float(np.mean([len(v) for v in gallery.values()])), 1), **t,
           "scene_recall": round(t["scene_hit"] / t["scene_total"], 4),
           "blur_recall": round(t["blur_hit"] / t["blur_total"], 4)}
    print("[TEST]", json.dumps(row, ensure_ascii=False), flush=True)


def E(k, *parts):
    return [e for p in parts for e in enroll[k][p]]


print("[TEST]", json.dumps({"test_photos": len(test), "outlier_cos": OUTLIER, "kept": kept}, ensure_ascii=False))
run("A 기준 2장", {k: refs[k] for k in keys})
run("B 기준 2장 + 선생님 확인 4장", {k: refs[k] + confirmed[k] for k in keys})
run("C 기준 2장 + 등록 정면", {k: refs[k] + E(k, "center") for k in keys})
run("D 기준 2장 + 등록 정면·작게", {k: refs[k] + E(k, "center", "small") for k in keys})
run("E 기준 2장 + 등록 정면·크게", {k: refs[k] + E(k, "center", "large") for k in keys})
run("F 기준 2장 + 등록 전부", {k: refs[k] + E(k, "center", "small", "large") for k in keys})
run("G 등록 전부만", {k: E(k, "center", "small", "large") for k in keys})
run("H 기준 2장 + 등록 방향별 평균", {k: refs[k] + proto[k] for k in keys})
run("I 기준 2장 + 등록 전부 + 선생님 확인 4장", {k: refs[k] + E(k, "center", "small", "large") + confirmed[k] for k in keys})
run("J 기준 2장 + 등록 방향별 평균 + 선생님 확인 4장", {k: refs[k] + proto[k] + confirmed[k] for k in keys})
