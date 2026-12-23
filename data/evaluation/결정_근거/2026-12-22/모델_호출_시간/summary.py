"""calls.csv를 README의 표로 요약해요. 실행: python summary.py"""
import csv
from collections import defaultdict
from pathlib import Path

rows = list(csv.DictReader(Path(__file__).with_name("calls.csv").open(encoding="utf-8")))
groups = defaultdict(list)
for row in rows:
    if row["status"] == "success":
        groups["전체"].append(float(row["seconds"]))
        groups[row["role"]].append(float(row["seconds"]))
print("호출", len(rows), "성공", len(groups["전체"]), "오류", [r["error"] for r in rows if r["status"] != "success"])
for name, values in sorted(groups.items(), key=lambda item: -len(item[1])):
    values.sort()
    at = lambda q: values[min(len(values) - 1, int(q * len(values)))]
    print(name, len(values), *(round(v, 1) for v in (at(.5), at(.95), at(.99), values[-1])))
for limit in (5, 10, 15, 20, 30):
    print(f"{limit}초 초과", sum(v > limit for v in groups["전체"]))
