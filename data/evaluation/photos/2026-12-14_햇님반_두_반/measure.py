"""별빛반만 있던 원에 만 5세 햇님반 20명을 더해, 지금 서버 판정으로 두 반 사진에서 아이를 얼마나 찾는지 잰다.

서버처럼 원 분류기 하나를 두 반 40명 얼굴로 학습하고, 사진마다 후보는 그 사진을 올린 반 아이로 좁힌다
(`decide(얼굴, 원, 기준 얼굴, 그 반 아이, 동의한 아이)` — `apps/api/app/core/class_photos.py`와 같은 호출).
별빛반 시험 사진·선생님 확인 사진은 등록 영상 측정, 별빛반 방향 사진은 방향 생성 측정에서 그대로 가져온다.

    PYTHONPATH=.:apps/api python data/evaluation/photos/2026-12-14_햇님반_두_반/measure.py
"""

import base64
import contextlib
import io
import itertools
import json
import random
import runpy
from pathlib import Path

import numpy as np

import agents.photos.decide as server
from agents.photos.decide import decide
from agents.photos.org_model import get_model
from agents.photos.faces import DET_SCORE, FIXTURE_DIR, Face

HERE = Path(__file__).resolve().parent
PHOTOS = HERE.parent
OUTLIER = 0.3  # 다른 측정과 같은 거르기: 자기 정면과 코사인이 이보다 낮은 등록 사진은 뺀다
SCENES = {"solo", "small_group", "group", "mixed"}


def decode(encoded):
    return np.frombuffer(base64.b64decode(encoded), dtype="<f2").astype(float)


def area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def star():
    """별빛반 자료: 등록 영상 측정이 쓰는 시험 사진·기준 2장·확인 4장 + 방향 생성 측정의 방향 사진."""
    with contextlib.redirect_stdout(io.StringIO()):
        data = runpy.run_path(str(PHOTOS / "2026-12-14_얼굴_등록_영상" / "measure_enroll.py"))
    shots = json.loads((PHOTOS / "2026-12-14_얼굴_방향_생성" / "gen_shots.json").read_text())["kids"]
    directions = {k: [decode(r["emb"]) for r in shots[k] if "emb" in r and r["front"] >= OUTLIER] for k in data["keys"]}
    return data, directions


def sun():
    """햇님반 자료: 저장소 햇님반 사진(sun/manifest.json)과 이 폴더의 특징값."""
    manifest = json.loads((FIXTURE_DIR / "sun" / "manifest.json").read_text())
    fixed = json.loads((HERE / "sun_faces.json").read_text())["photos"]
    faces = {f: [Face(r["box"], r["det"], decode(r["emb"])) for r in v["faces"] if r["det"] >= DET_SCORE] for f, v in fixed.items()}
    photos = {p["file"]: p for p in manifest["photos"]}
    keys = [c["key"] for c in manifest["children"]]
    refs = {}
    for k in keys:
        refs[k] = []
        for view in ("front", "side"):
            found = faces.get(f"sun/faces/{k}_{view}.jpg") or []
            if found:
                refs[k].append(max(found, key=lambda f: area(f.box)).emb)
    rng, confirmed, held = random.Random(0), {}, set()
    for k in keys:
        solos = [f for f, p in photos.items() if p["kind"] == "solo" and [c["key"] for c in p["children"]] == [k] and len(faces[f]) == 1]
        pick = rng.sample(solos, min(4, len(solos)))
        confirmed[k] = [faces[f][0].emb for f in pick]
        held.update(pick)
    test = [f for f, p in photos.items() if p["kind"] in SCENES | {"blurry"} and f not in held and p.get("from") not in held]
    shots = json.loads((HERE / "sun_dir_shots.json").read_text())["kids"]
    directions = {}
    for k in keys:
        front = refs[k][0] / np.linalg.norm(refs[k][0])
        directions[k] = [v for v in (decode(r["emb"]) for r in shots.get(k, []) if "emb" in r) if float(v @ front) >= OUTLIER]
    return {"keys": keys, "photos": photos, "faces": faces, "refs": refs, "confirmed": confirmed, "test": test,
            "held": held, "directions": directions}


def decide_in_class(faces, org, gallery, members, consented, guard=False):
    """서버 decide와 같고 한 곳만 다르다: 원 전체 확률을 그 반(후보) 아이끼리 다시 나눈 뒤 0.4를 본다.
    guard=True면 원 전체 1등이 다른 반 아이인 얼굴은 자동으로 붙이지 않는다(선생님 확인으로)."""
    model = get_model(org, gallery)
    eligible = set(members) & set(consented)
    ranked = []
    for index, face in enumerate(faces):
        probabilities = model.probabilities(face.emb)
        total = sum(v for k, v in probabilities.items() if k in eligible) or 1.0
        candidates = sorted(((k, v / total) for k, v in probabilities.items() if k in eligible), key=lambda item: -item[1])
        if guard and max(probabilities, key=probabilities.get) not in eligible:
            candidates = []
        ranked.append((index, face, candidates))
    ranked.sort(key=lambda row: -row[2][0][1] if row[2] else 0)
    used, results = set(), {}
    for index, face, candidates in ranked:
        candidates = [(k, v) for k, v in candidates if k not in used]
        state, child = "unknown", None
        if candidates and candidates[0][1] >= server.AUTO_PROBABILITY:
            winner = candidates[0][0]
            if float((np.asarray(gallery[winner]) @ face.emb).max()) >= server.AUTO_COSINE:
                state, child = "auto", winner
                used.add(child)
        results[index] = {"decision": state, "child_id": child}
    return [results[index] for index in range(len(faces))]


def run(org, gallery, groups, judge=decide):
    """groups: (반 이름, 그 반 아이, 시험 사진 목록, 사진 정보, 얼굴). 분류기는 gallery 전체(원)로 한 번 학습된다."""
    out = {}
    for name, members, test, photos, faces in groups:
        t = dict.fromkeys(("hit", "total", "blur_hit", "blur_total", "wrong", "visitor_wrong", "outside"), 0)
        for f in test:
            photo = photos[f]
            truth = {c["key"] for c in photo["children"]}
            mine = truth & set(members)
            rows = judge(faces[f], org, gallery, members, members)
            tags = {r["child_id"] for r in rows if r["decision"] == "auto"}
            bad = len(tags - mine)
            t["wrong"] += bad
            if truth - set(members):
                t["visitor_wrong"] += bad  # 다른 반 아이가 섞인 사진(별빛반 사진의 바다, 마당 사진의 별빛반 아이)
            if photo["kind"] == "unknown_kids":
                t["outside"] += len(tags)
            if photo["kind"] in SCENES:
                t["hit"] += len(tags & mine)
                t["total"] += len(mine)
            elif photo["kind"] == "blurry":
                t["blur_hit"] += len(tags & mine)
                t["blur_total"] += len(mine)
        out[name] = t
    return out


def line(label, name, t):
    pct = t["hit"] / t["total"] if t["total"] else 0
    blur = t["blur_hit"] / t["blur_total"] if t["blur_total"] else 0
    return (f"[TEST] {label} | {name} 장면 {t['hit']}/{t['total']} ({pct:.1%}) 잘못 {t['wrong']}"
            f" (다른 반 아이 섞인 사진에서 {t['visitor_wrong']}) 명단 밖 {t['outside']} | 흐린 {t['blur_hit']}/{t['blur_total']} ({blur:.1%})")


def main():
    s, star_dirs = star()
    h = sun()
    star_keys = [k for k in s["keys"] if k != "SEED-BADA"]
    sun_keys = h["keys"] + ["SEED-BADA"]  # 바다는 원래 햇님반 아이
    refs = {**s["refs"], **h["refs"]}
    confirmed = {**s["confirmed"], **h["confirmed"]}
    directions = {**star_dirs, **h["directions"]}
    print(f"[TEST] 별빛반 시험 사진 {len(s['test'])}장, 햇님반 시험 사진 {len(h['test'])}장(확인용 독사진 {len(h['held'])}장 제외)", flush=True)
    for k in sun_keys:
        print(f"[TEST] 햇님반 {k}: 기준 {len(refs[k])} 확인 {len(confirmed[k])} 방향 {len(directions[k])}", flush=True)

    fronts = {k: refs[k][0] / np.linalg.norm(refs[k][0]) for k in s["keys"] + h["keys"]}
    for label, ks in (("별빛반 21명", s["keys"]), ("햇님반 새 19명", h["keys"])):
        c = np.array([float(fronts[a] @ fronts[b]) for a, b in itertools.combinations(ks, 2)])
        print(f"[TEST] 다른 아이 정면끼리 닮음 {label}: 평균 {c.mean():.3f} 0.5 넘음 {(c > 0.5).sum()}/{len(c)}", flush=True)

    def gallery(keys, *parts):
        return {k: list(refs[k]) + [v for part in parts for v in part[k]] for k in keys}

    conditions = {"A 기준 2장": (), "B 기준 + 선생님 확인 4장": (confirmed,),
                  "K 기준 + 방향 사진 10장": (directions,), "M 기준 + 방향 10장 + 확인 4장": (directions, confirmed)}
    for label, parts in conditions.items():
        # 지금까지 측정한 방식: 별빛반 사진만, 원에 21명(바다 포함), 후보도 21명
        alone = run("alone-" + label, gallery(s["keys"], *parts),
                    [("별빛반만 있는 원", s["keys"], s["test"], s["photos"], s["faces"])])
        print(line(label, "별빛반만 있는 원", alone["별빛반만 있는 원"]), flush=True)
        both = run("both-" + label, gallery(star_keys + sun_keys, *parts),
                   [("두 반 원 · 별빛반", star_keys, s["test"], s["photos"], s["faces"]),
                    ("두 반 원 · 햇님반", sun_keys, h["test"], h["photos"], h["faces"])])
        for name, t in both.items():
            print(line(label, name, t), flush=True)
        fixed = run("both-" + label, gallery(star_keys + sun_keys, *parts),
                    [("두 반 원 · 별빛반 · 반 안에서 다시 나눈 확률", star_keys, s["test"], s["photos"], s["faces"]),
                     ("두 반 원 · 햇님반 · 반 안에서 다시 나눈 확률", sun_keys, h["test"], h["photos"], h["faces"])], judge=decide_in_class)
        for name, t in fixed.items():
            print(line(label, name, t), flush=True)
        guarded = run("both-" + label, gallery(star_keys + sun_keys, *parts),
                      [("두 반 원 · 별빛반 · 반 안 확률 + 다른 반 1등이면 보류", star_keys, s["test"], s["photos"], s["faces"]),
                       ("두 반 원 · 햇님반 · 반 안 확률 + 다른 반 1등이면 보류", sun_keys, h["test"], h["photos"], h["faces"])],
                      judge=lambda *a: decide_in_class(*a, guard=True))
        for name, t in guarded.items():
            print(line(label, name, t), flush=True)


if __name__ == "__main__":
    main()
