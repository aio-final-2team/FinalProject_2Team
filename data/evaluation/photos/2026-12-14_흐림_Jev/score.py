"""저장한 분산과 응답으로 흐림 판정을 다시 계산하고 건별 채점표와 대조해요."""

import json
from pathlib import Path
from statistics import mean, median


def rows(name):
    return [json.loads(line) for line in Path(__file__).with_name(name + ".jsonl").read_text(encoding="utf-8").splitlines()]


gold = {r["id"]: r["gold"] for r in rows("cases")}
lap = {r["id"]: r["score"] < 130 for r in rows("lap")}
jev = {r["id"]: r["answers"]["answer"]["noul"] for r in rows("jev")}
assert gold.keys() == lap.keys() == jev.keys() and len(gold) == 100
scores = rows("scores")
print("방식 | 맞음 | 놓침 | 오탐 | 보류 | 중앙값 | 건당 평균")
for method, label in [("current", "라플라시안"), ("jev", "Jev"), ("review", "Jev + 보류"),
                      ("either", "조합"), ("either_review", "조합 + 보류")]:
    group = [r for r in scores if r["method"] == method]
    assert len(group) == len(gold) and {r["id"] for r in group} == gold.keys()
    missed = false_alarm = held = 0
    for row in group:
        key = row["id"]
        first = method in ("current", "either", "either_review") and lap[key]
        pred = first or (method != "current" and jev[key] >= 0.5)
        hold = method.endswith("review") and not first and 0.3 <= jev[key] <= 0.7
        assert (gold[key], pred, hold) == (row["gold"], row["pred"], row["hold"])
        if hold:
            held += 1
        elif pred != gold[key]:
            missed += int(not pred)
            false_alarm += int(pred)
    total = len(group) - held
    ms = median(r["ms"] for r in group)
    usd = mean(r["nano_usd"] for r in group) / 1e9
    print(f"{label} | {total - missed - false_alarm}/{total} | {missed} | {false_alarm} | {held} | {ms:.0f} ms | ${usd:.8f}")
