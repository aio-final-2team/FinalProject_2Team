"""저장된 답의 날짜와 시각이 정답과 같은지 세요. AI는 부르지 않아요."""
import json
from collections import Counter
from pathlib import Path


def value(answer):
    # 시각이 있으면 후보를 고를 때 오전·오후 칸은 쓰지 않아요(slots.preference_key). 요일은 날짜가 있으면 겹치는 정보예요.
    timed = "after" in answer or "before" in answer
    skip = {"part_of_day"} if timed else set()
    return {k: v for k, v in answer.items() if k not in skip | ({"weekdays"} if "date_from" in answer else set())}


count = Counter()
for line in (Path(__file__).parent / "results.jsonl").open(encoding="utf-8"):
    row = json.loads(line)
    timed = {"after", "before"} & row["expected"].keys()
    for name in (row["part"], f"  {row['text']}", "모두"):
        key = (name, row["revision"])
        count[key, "모두"] += 1
        count[key, "맞음"] += value(row["actual"]) == row["expected"]
        count[key, "시각 있음"] += bool(timed)
        count[key, "시각 빠짐"] += bool(timed) and not {"after", "before"} & row["actual"].keys()
        count[key, "AI 부름"] += len(row["raw_answers"])
for key in dict.fromkeys(k for k, _ in count):
    print(*key, *(f"{n} {count[key, n]}" for n in ("맞음", "모두", "시각 빠짐", "시각 있음", "AI 부름")))
