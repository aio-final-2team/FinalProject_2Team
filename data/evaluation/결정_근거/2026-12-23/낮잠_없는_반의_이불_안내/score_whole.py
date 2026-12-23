"""문의 전체로 다시 잰 답을 세어요: python score_whole.py"""
import json
import random
from collections import defaultdict
from pathlib import Path
from statistics import median

ROWS = [json.loads(line) for line in (Path(__file__).parent / "전체_답별.jsonl").read_text(encoding="utf-8").splitlines()]
ARMS = ("전 1", "전 2", "후 1", "후 2")
FOUR = {"C05", "C06", "H18", "H20"}  # 48문항에 든 반 조건 문항


def chance(rows, check, down):
    """전과 후를 문항 안에서 섞어 다시 나눴을 때, 실제 이상으로 줄거나(down) 는 비율이에요."""
    groups, rng = defaultdict(list), random.Random(1223)
    for row in rows:
        groups[row["번호"]].append(check(row))
    real = sum(check(row) for row in rows if row["판"].startswith("후"))
    hit = 0
    for _ in range(10_000):
        fake = sum(sum(rng.sample(values, len(values) // 2)) for values in groups.values())
        hit += fake <= real if down else fake >= real
    return hit / 10_000


def line(name, rows, check, keep):
    n = [sum(check(row) for row in rows if row["판"] == arm) for arm in ARMS]
    before, after = n[0] + n[1], n[2] + n[3]
    print(f"{name} | 판마다 {len(rows) // 4}번 | {n} | {before} → {after} | 우연 {chance(rows, check, after < before)} |",
          "지킴" if keep(before, after, len(rows) / 2) else "못 지킴")


wrong = lambda row: row["판정"] == "틀림"
unanswered = lambda row: row["판정"] == "답 못 받음"
target = [row for row in ROWS if row["묶음"] == "반 조건" or row["번호"] in FOUR]
whole = [row for row in ROWS if row["묶음"] == "48문항"]
rest = [row for row in ROWS if row["묶음"] == "나머지 52문항"]
line("1. 반 조건 11문항: 틀림 + 답 못 받음, 절반 이하", target, lambda r: r["판정"] != "맞음", lambda b, a, n: a <= b / 2)
line("3. 48문항: 틀림이 늘지 않음", whole, wrong, lambda b, a, n: a <= b)
line("4. 48문항: 빈 카드가 192번에 2번 넘게 늘지 않음", whole, lambda r: r["빈 카드"], lambda b, a, n: a - b <= 2 * n / 192)
line("5. 나머지 52문항: 틀림이 늘지 않음", rest, wrong, lambda b, a, n: a <= b)
line("5. 나머지 52문항: 답 못 받음이 80번에 2번 넘게 늘지 않음", rest, unanswered, lambda b, a, n: a - b <= 2 * n / 80)

print("\n문항마다 틀림 / 답 못 받음 (전 1, 전 2, 후 1, 후 2)")
for key in sorted({row["번호"] for row in ROWS}):
    rows = [row for row in ROWS if row["번호"] == key]
    counts = [[sum(check(row) for row in rows if row["판"] == arm) for arm in ARMS] for check in (wrong, unanswered)]
    if any(map(any, counts)):
        print(f"  {key}: {counts[0]} / {counts[1]}")
print("\n답 시간 가운데 값(초)")
for name, rows in (("48문항", whole), ("59문항", [row for row in ROWS if row["묶음"] != "48문항"])):
    print(f"  {name}:", [round(median(row["초"] for row in rows if row["판"] == arm), 1) for arm in ARMS])
