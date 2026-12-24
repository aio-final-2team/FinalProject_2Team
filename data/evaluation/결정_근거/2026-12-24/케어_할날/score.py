"""[TEST] 채점. 통과선(재기 전 고정): 날짜 정확 ≥95% · 부탁인데 케어에 안 뜬 것 0 · 부탁 아닌데 뜬 것 ≤2% · 다른 집 아이 칸 0."""
import json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
from collections import Counter

cases = {c["id"]: c for c in json.load(open(HERE / "cases.json"))}


def load(label):
    return [json.loads(l) for l in open(HERE / f"raw_{label}.jsonl")]


def produced(res, label):
    items = res["care"]
    if label == "base":  # 지금 판: 고른 종류의 요청만 케어에 뜨고(섞인 투약은 카드뿐), 날짜는 늘 보낸 날, 형제 칸 없음
        kind, sent = cases[res["id"]]["kind"], cases[res["id"]]["sent_at"][:10]
        items = [dict(i, date=sent) for i in items if i["type"] == kind and i["child"] == "self"]
    return items


def score(label):
    rows = load(label)
    s = Counter()
    fails = []
    for res in rows:
        case = cases[res["id"]]
        got = produced(res, label)
        if res["error"]:
            s["error"] += 1
        want = case["expect"]["care"]
        if case["group"] == "notrequest":
            s["nr_runs"] += 1
            if got:
                s["nr_false"] += 1; fails.append((res["id"], res["rep"], "부탁 아닌데 뜸", got))
            continue
        pool = list(got)
        for w in want:
            s["want"] += 1
            hit = next((g for g in pool if g["type"] == w["type"] and g["child"] == w["child"]), None)
            if not hit:
                s["missing"] += 1; fails.append((res["id"], res["rep"], "안 뜸", w)); continue
            pool.remove(hit)
            s["dated"] += 1
            if hit["date"] == w["date"]:
                s["date_ok"] += 1
            else:
                fails.append((res["id"], res["rep"], "날짜", w["date"], hit["date"]))
        for extra in pool:
            s["extra"] += 1; fails.append((res["id"], res["rep"], "더 뜸", extra))
            if extra["child"] not in ("self", "sibling"):
                s["other_family"] += 1
        if case["expect"]["other_child"]:
            s["oc_want"] += 1; s["oc_hit"] += bool(res["other_child"])
    return s, fails


for label in sys.argv[1:]:
    s, fails = score(label)
    date = s["date_ok"] / max(s["want"], 1)
    print(f"== {label}: 날짜 정확 {s['date_ok']}/{s['want']} = {date:.1%} (기준 ≥95%) · 안 뜬 것 {s['missing']} (기준 0) · "
          f"부탁 아닌데 뜸 {s['nr_false']}/{s['nr_runs']} = {s['nr_false']/max(s['nr_runs'],1):.1%} (기준 ≤2%) · "
          f"다른 집 아이 칸 {s['other_family']} (기준 0) · 더 뜬 것 {s['extra']} · 다른 집 아이 표시 {s['oc_hit']}/{s['oc_want']} · 오류 {s['error']}")
    for f in fails:
        print("   ", *f)
