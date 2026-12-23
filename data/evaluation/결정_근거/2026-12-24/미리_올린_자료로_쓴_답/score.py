"""저장된 답을 다시 세어요: python score.py"""
import json
import random
from collections import defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).parent
ARMS = ("전 1", "전 2", "후 1", "후 2")


def load(name):
    return [json.loads(line) for line in (HERE / name).read_text(encoding="utf-8").splitlines()]


def chance(rows, check, down):
    """전과 후를 문항 안에서 섞어 다시 나눴을 때, 실제만큼 줄거나(down) 는 비율이에요."""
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


def wrong(row):
    return row["판정"] == "틀림"


def unanswered(row):
    return row["판정"] == "답 못 받음"


rows = load("답별.jsonl")
kind = {line.split(",")[0]: line.split(",")[2] for line in (HERE / "문항.csv").read_text(encoding="utf-8").splitlines()}
january = [r for r in rows if r["묶음"] == "1월"]
rest = [r for r in rows if r["묶음"] == "나머지 20문항"]
whole = [r for r in rows if r["묶음"] == "48문항"]
asked = [r for r in rows if r["묶음"] != "48문항"]
now = [r for r in asked if kind[r["번호"]] in ("오늘", "끝난 안내")]
line("1. 1월 14문항: 답 못 받음, 절반 이하", january, unanswered, lambda b, a, n: a <= b / 2)
line("2. 나머지 20문항: 답 못 받음이 80번에 2번 넘게 늘지 않음", rest, unanswered, lambda b, a, n: a - b <= 2 * n / 80)
line("3. 41문항: 틀림이 늘지 않음", asked, wrong, lambda b, a, n: a <= b)
line("4. 오늘·끝난 안내 13문항: 틀림이 늘지 않음", now, wrong, lambda b, a, n: a <= b)
line("6. 48문항: 틀림이 늘지 않음", whole, wrong, lambda b, a, n: a <= b)
line("6. 48문항: 답 못 받음이 192번에 2번 넘게 늘지 않음", whole, unanswered, lambda b, a, n: a - b <= 2 * n / 192)
line("   48문항: 그중 빈 카드", whole, lambda r: r["빈 카드"], lambda b, a, n: a - b <= 2 * n / 192)

print("\n문항마다 틀림 / 답 못 받음 (전 1, 전 2, 후 1, 후 2)")
for key in sorted({row["번호"] for row in rows}):
    mine = [row for row in rows if row["번호"] == key]
    counts = [[sum(check(row) for row in mine if row["판"] == arm) for arm in ARMS] for check in (wrong, unanswered)]
    if any(map(any, counts)):
        print(f"  {key}: {counts[0]} / {counts[1]}")
print("\n답 시간 가운데 값(초)")
for name, part in (("41문항", asked), ("48문항", whole)):
    print(f"  {name}:", [round(median(r["초"] for r in part if r["판"] == arm), 1) for arm in ARMS])

print("\n견준 다른 안: 답을 쓰는 규칙에 한 줄 더하기 (전 / 후)")
other = load("다른_안_답별.jsonl")
for group, label in (("1월", "답 못 받음"), ("나머지 20문항", "답 못 받음"), ("나머지 20문항", "틀림"), ("48문항", "틀림"), ("48문항", "빈 카드")):
    part = [r for r in other if r["묶음"] == group]
    count = [sum(r["판정"] == label for r in part if r["판"] == arm) for arm in ("전", "후")]
    print(f"  {group} {label}: {len(part) // 2}번 중 {count[0]} → {count[1]}")

print("\n선생님이 쓰는 'AI에게 묻기'")
staff = load("AI에게_묻기_답별.jsonl")
ahead = [r for r in staff if r["묶음"] == "앞일"]
present = [r for r in staff if r["묶음"] == "지금"]
others = [r for r in staff if r["묶음"] == "나머지"]
three = [r for r in staff if r["번호"] in ("D02", "F04", "F12")]
line("1. 앞일 9문항: 맞음이 8번 이상 늘어남", ahead, lambda r: r["판정"] == "맞음", lambda b, a, n: a >= b + 8)
line("2. 지금 일 6문항: 틀린 말이 늘지 않음", present, lambda r: r["판정"] == "틀린 말", lambda b, a, n: a <= b)
line("3. 나머지 45문항: 틀린 말이 늘지 않음", others, lambda r: r["판정"] == "틀린 말", lambda b, a, n: a <= b)
line("4. 못 찾던 세 문항: '자료에서 못 찾았어요'가 절반 이하", three, lambda r: r["답"] == "자료에서 못 찾았어요", lambda b, a, n: a <= b / 2)
