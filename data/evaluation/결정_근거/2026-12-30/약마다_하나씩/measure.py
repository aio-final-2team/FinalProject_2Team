"""[TEST] 한 글에 적힌 약을 하나씩 맞게 나누는지 실제 AI로 재요. 지어낸 글만 쓰고 DB는 쓰지 않아요.

저장소 최상위에서: PYTHONPATH=.:apps/api python measure.py split 3 > raw/split.jsonl
채점: python measure.py score raw/split.jsonl
"""
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)
BANK = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
TODAY = date.fromisoformat(BANK["today"])
KEYS = ("medication_name", "medication_dose", "medication_time")
WAYS = {"첫 글": {}, "고른 카드": {"chosen": "medication"}}


def run(job):
    from app.core import parent_ask
    case, way, turn = job
    closed = {date(2027, 1, 1)} | {d for n in range(32) if (d := TODAY + timedelta(days=n)).weekday() > 4}
    start = time.monotonic()
    got = parent_ask.plan(case["q"], names=("하늘",), today=TODAY, events=[], closed=closed, **WAYS[way])
    return dict(id=case["id"], way=way, turn=turn, seconds=round(time.monotonic() - start, 2), got=got)


def near(got, want):
    """"점심 먹고"와 "점심 먹고 나서"처럼 한쪽이 더 길게 옮긴 것은 같아요."""
    a, b = ("".join(x.split()) for x in (got, want))
    return a in b or b in a


def judge(case, got):
    """(모두 같음, 있으면 안 되는 일)"""
    send = got["send"] or {}
    care = {k: v for k, v in (send.get("care") or {}).items() if v}
    meds = send.get("meds") or ([care] if care else [])
    want, left, bad = case["want"], list(case["want"]), []
    exact = send.get("type") == "medication" and len(meds) == len(want)
    for med in meds:
        name, dose, when = (med.get(k) for k in KEYS)
        # 같은 이름이 두 줄이면(한 약 두 번) 때가 맞는 줄부터
        same = [w for w in left if name and near(name, w[0])]
        hit = next((w for w in same if when and near(when, w[2])), same[0] if same else None)
        if hit is None:
            exact = False
            if name:
                bad.append("약 하나를 둘로 나눔" if len(want) == 1 else "없는 약")
            continue
        left.remove(hit)
        for value, right in ((dose, hit[1]), (when, hit[2])):
            if value and not (right and near(value, right)):
                bad.append("다른 약의 양이나 때")
                exact = False
            elif bool(value) != bool(right):
                exact = False
    if left and meds:
        exact = False
        bad.append("약을 빠뜨림")
    return exact, bad


def score(path):
    cases = {c["id"]: c for c in BANK["cases"]}
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]
    by, bad, wrong, none = Counter(), Counter(), Counter(), 0
    for row in rows:
        case = cases[row["id"]]
        if row["got"]["source"] != "ai":
            none += 1
            continue
        exact, no = judge(case, row["got"])
        by[case["group"], exact] += 1
        by[row["way"], exact] += 1
        bad.update((why, row["id"]) for why in no)
        if not exact:
            send = row["got"]["send"] or {}
            wrong[case["id"], case["q"], json.dumps(send.get("meds") or send.get("care"), ensure_ascii=False)] += 1
    print("==", sum(by[w, True] for w in WAYS), "/", len(rows), "· AI 답 못 받음", none)
    for group in [*WAYS, *dict.fromkeys(c["group"] for c in cases.values())]:
        print("  ", group, by[group, True], "/", by[group, True] + by[group, False])
    print("   있으면 안 되는 것:", dict(bad) or 0)
    seconds = sorted(r["seconds"] for r in rows)
    print("   가운데", seconds[len(seconds) // 2], "초")
    for key, n in sorted(wrong.items()):
        print("   틀림", n, *key, sep=" | ")


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(sys.argv[2])
        sys.exit()
    from app.core import ai_runs, parent_ask
    ai_runs.record = lambda **_: None
    parent_ask.DEADLINE = 60
    with ThreadPoolExecutor(6) as pool:
        for row in pool.map(run, [(c, w, t) for t in range(1, int(sys.argv[2]) + 1) for w in WAYS for c in BANK["cases"]]):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
