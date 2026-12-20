"""같은 시험 사진과 선생님 확인 사진을 두고 등록 얼굴과 자동 판정 조건을 바꿔 본다."""

import base64
import contextlib
import io
import json
import runpy
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

import numpy as np

import agents.photos.decide as server
from agents.photos.org_model import get_model

HERE = Path(__file__).resolve().parent
VIDEO = HERE.parent / "2026-12-14_얼굴_등록_영상" / "measure_enroll.py"
SCENES = {"solo", "small_group", "group"}


def decode(row):
    return np.frombuffer(base64.b64decode(row["emb"]), dtype="<f2").astype(float)


def load():
    # 영상 측정이 고른 시험 사진·확인 독사진·방향평균을 그대로 쓴다.
    with contextlib.redirect_stdout(io.StringIO()):
        data = runpy.run_path(str(VIDEO))
    angles = json.loads((HERE / "gen_shots.json").read_text())["kids"]
    variants = json.loads((HERE / "gen_var_shots.json").read_text())["kids"]
    bg = json.loads((HERE / "gen_bg_shots.json").read_text())["rows"]
    generated, means, varied = {}, {}, {}
    for key in data["keys"]:
        groups = defaultdict(list)
        generated[key] = []
        for row in angles[key]:
            if "emb" not in row or row["front"] < data["OUTLIER"]:
                continue
            vec = decode(row)
            generated[key].append(vec)
            angle = row["angle"]
            group = next(s for s in ("up", "down", "left", "right") if s in angle)
            groups[group].append(vec)
        centers = [np.mean(v, axis=0) for v in groups.values()]
        means[key] = [v / np.linalg.norm(v) for v in centers]
        varied[key] = [decode(r) for r in variants[key] if "emb" in r and r["front"] >= data["OUTLIER"]]

    def combine(*parts):
        return {k: data["refs"][k] + [v for part in parts for v in part[k]] for k in data["keys"]}

    video, confirmed = data["proto"], data["confirmed"]
    galleries = {
        "A": combine(), "B": combine(confirmed), "J": combine(video, confirmed),
        "K": combine(generated), "L": combine(means),
        "M": combine(generated, confirmed), "N": combine(means, confirmed),
        "O": combine(video, generated), "P": combine(video, generated, confirmed),
        "Q": combine(generated, varied), "R": combine(generated, varied, confirmed),
        "S": combine(video, generated, varied, confirmed),
    }
    for name in ("P", "R"):
        galleries[name + "+bg"] = {**galleries[name], "__bg__": [decode(r) for r in bg if "emb" in r]}
    return data, galleries, angles, variants


def ratio_tags(faces, name, gallery, keys, ratio, minimum):
    """서버처럼 확률이 큰 얼굴부터 붙인다. 추가 조건에서만 2등과 명단 밖 묶음을 비교한다."""
    model = get_model(name, gallery)
    ranked = []
    for face in faces:
        prob = model.probabilities(face.emb)
        candidates = [k for k in sorted(prob, key=prob.get, reverse=True) if k in keys]
        ranked.append((face, prob, candidates))
    used = set()
    for face, prob, candidates in sorted(ranked, key=lambda row: -row[1][row[2][0]]):
        remaining = [k for k in candidates if k not in used]
        if not remaining:
            continue
        winner = remaining[0]
        second = max(prob[remaining[1]] if len(remaining) > 1 else 0, prob.get("__bg__", 0))
        cos = float((np.asarray(gallery[winner]) @ face.emb).max())
        default = prob[winner] >= server.AUTO_PROBABILITY and cos >= server.AUTO_COSINE
        if default or (second > 0 and prob[winner] / second >= ratio and cos >= minimum):
            used.add(winner)
    return used


def evaluate(data, name, gallery, ratio=None, minimum=None):
    keys = data["keys"]
    hits = total = wrong = outside = 0
    misses = []
    for file in data["test"]:
        photo, faces = data["photos"][file], data["faces"][file]
        truth = {c["key"] for c in photo["children"]}
        if ratio:
            tags = ratio_tags(faces, name, gallery, keys, ratio, minimum)
        else:
            rows = server.decide(faces, name, gallery, keys, keys)
            tags = {r["child_id"] for r in rows if r["decision"] == "auto"}
        wrong += len(tags - truth)
        if photo["kind"] == "unknown_kids":
            outside += len(tags)
        if photo["kind"] in SCENES:
            hits += len(tags & truth)
            total += len(truth)
            if name == "P" and not ratio:
                model = get_model(name, gallery)
                for key in sorted(truth - tags):
                    # 장면별 정답은 명단뿐이라 해당 아이 확률이 가장 높은 얼굴을 골라 본다.
                    row = max(rows, key=lambda r: model.probabilities(r["face"].emb)[key])
                    prob = model.probabilities(row["face"].emb)
                    first = row["decision"] == "ambiguous" and row["candidates"][0]["child_id"] == key
                    misses.append((file, key, row["face"], prob[key], max(prob, key=prob.get), first))
    rule = f"추가 배수≥{ratio} 코사인≥{minimum}" if ratio else f"확률≥{server.AUTO_PROBABILITY} 코사인≥{server.AUTO_COSINE}"
    print(f"[TEST] {name} {rule} 장면 {hits}/{total} ({hits/total:.1%}) 잘못 {wrong} 명단 밖 {outside}", flush=True)
    return misses


def main():
    data, galleries, angles, variants = load()
    print("[TEST] 시험", len(data["test"]), dict(Counter(data["photos"][f]["kind"] for f in data["test"])))
    for label, kids in (("방향", angles), ("변형", variants)):
        rows = [row for group in kids.values() for row in group]
        kept = sum("emb" in r and r["front"] >= data["OUTLIER"] for r in rows)
        print("[TEST]", label, len(rows), "특징값", sum("emb" in r for r in rows),
              "자기 아이 1등", sum(r.get("rank") == 1 for r in rows), "사용", kept)
    yaw = [abs(r["yaw"]) for group in angles.values() for r in group if r["angle"].endswith("90") and "yaw" in r]
    print("[TEST] 옆얼굴 좌우 절댓값", min(yaw), "~", max(yaw), "명단 밖 묶음", len(galleries["P+bg"]["__bg__"]))
    for name, gallery in galleries.items():
        misses = evaluate(data, name, gallery)
        if name == "P":
            kinds = Counter(data["photos"][m[0]]["kind"] for m in misses)
            print("[TEST] P 놓침", len(misses), dict(kinds), "모델 1등", sum(m[1] == m[4] for m in misses),
                  "확인 후보 1등", sum(m[5] for m in misses))
    for names, thresholds in [
        (("P", "N", "R", "S"), [(0.35, 0.5), (0.3, 0.5)]),
        (("P", "N"), [(0.4, 0.45), (0.3, 0.45)]),
        (("P+bg", "R+bg"), [(0.3, 0.5), (0.25, 0.5)]),
    ]:
        for prob, cos in thresholds:
            with patch.object(server, "AUTO_PROBABILITY", prob), patch.object(server, "AUTO_COSINE", cos):
                for name in names:
                    evaluate(data, name, galleries[name])
    for name in ("P", "R", "P+bg", "R+bg"):
        rules = [(3, 0.55), (2, 0.55), (2, 0.5)]
        rules += [(1.5, 0.5)] if "+bg" in name else [(3, 0.6), (2.5, 0.55), (2, 0.6), (1.5, 0.6)]
        for ratio, minimum in rules:
            evaluate(data, name, galleries[name], ratio, minimum)


if __name__ == "__main__":
    main()
