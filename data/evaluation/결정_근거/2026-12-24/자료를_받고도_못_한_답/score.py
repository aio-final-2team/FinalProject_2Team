"""저장된 답을 다시 세어요: python score.py"""
import csv
import json
import random
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).parent
ROWS = [json.loads(line) for line in (HERE / "답별.jsonl").read_text(encoding="utf-8").splitlines()]
GROUP = {row["번호"]: row["묶음"] for row in csv.DictReader((HERE / "문항.csv").open(encoding="utf-8"))}
ARMS = ("전", "규칙만", "다시 찾기")


def of(rows, arm):
    return [row for row in rows if row["판"].startswith(arm)]


def chance(rows, arm, check, down):
    """전과 이 판을 문항 안에서 섞어 다시 나눴을 때, 실제만큼 줄거나(down) 는 비율이에요."""
    groups, rng = defaultdict(list), random.Random(1223)
    for row in of(rows, "전") + of(rows, arm):
        groups[row["번호"]].append(check(row))
    real, hit = sum(map(check, of(rows, arm))), 0
    for _ in range(5_000):
        fake = sum(sum(rng.sample(values, len(values) // 2)) for values in groups.values())
        hit += fake <= real if down else fake >= real
    return hit / 5_000


for group in ("전부터 쓰던 89", "새 26"):
    rows = [row for row in ROWS if GROUP[row["번호"]] == group]
    for verdict in ("못 함", "틀림"):
        def check(row, verdict=verdict):
            return row["판정"] == verdict
        before = sum(map(check, of(rows, "전")))
        print(f"\n{group}문항 · {verdict} (판마다 {len(rows) // 3}번)")
        for arm in ARMS:
            once = [sum(map(check, of(rows, f"{arm} {n}"))) for n in (1, 2)]
            after = sum(once)
            luck = "" if arm == "전" else f"우연 {chance(rows, arm, check, after < before)}"
            if arm == "전":
                kept = ""
            elif verdict == "틀림" or (group == "새 26" and before < 12):
                kept = "지킴" if after <= before else "못 지킴"
            else:
                kept = "지킴" if after <= before / 2 else "못 지킴"
            print(f"  {arm}: {once} = {after} {luck} {kept}")

print("\n결론은 확인하겠다고 남긴 답 (전, 규칙만, 다시 찾기)")
for group in ("전부터 쓰던 89", "새 26"):
    print(f"  {group}문항:", [sum(row["결론 빠짐"] for row in of(ROWS, arm) if GROUP[row["번호"]] == group) for arm in ARMS])

print("\n겨울 놀이 준비물(H07)을 맞음으로 바꾼 틀린 답, 전부터 쓰던 89문항 (전, 규칙만, 다시 찾기)")
print(" ", [sum(row["판정"] == "틀림" and row["번호"] != "H07" for row in of(ROWS, arm)) for arm in ARMS])

print("\n낮잠을 안 자는 반 아이의 낮잠·이불 질문 3개를 맞게 답한 수 (판마다 48번. 전, 규칙만, 다시 찾기)")
print(" ", [sum(row["판정"] == "맞음" and row["번호"] in ("C03", "C04", "H19") for row in of(ROWS, arm)) for arm in ARMS])

print("\n뜻으로 찾기를 켠 9문항 (판마다 144번. 못 함 / 틀림)")
near = [json.loads(line) for line in (HERE / "뜻으로_찾기_답별.jsonl").read_text(encoding="utf-8").splitlines()]
for arm in ARMS:
    print(f"  {arm}:", [sum(row["판정"] == v for row in of(near, arm)) for v in ("못 함", "틀림")])

print("\n문제 든 초안을 거른 수 / 문제없는 초안을 잘못 막은 수")
drafts = [json.loads(line) for line in (HERE / "초안_검사.jsonl").read_text(encoding="utf-8").splitlines()]
for arm in ARMS:
    bad, good = ([row for row in drafts if row["판"] == arm and row["문제 있음"] is kind] for kind in (True, False))
    print(f"  {arm}: {sum(row['걸림'] for row in bad)}/{len(bad)} · {sum(row['걸림'] for row in good)}/{len(good)}")

print("\n방학과 졸업식을 한 글에 물었을 때 졸업식 날짜를 알린 수")
both = [json.loads(line) for line in (HERE / "방학과_졸업식.jsonl").read_text(encoding="utf-8").splitlines()]
for arm in ("고치기 전", "고친 뒤"):
    mine = [row for row in both if row["판"] == arm]
    print(f"  {arm}: {sum(any('2월 26일' in c['보호자에게 갈 글'] or '02-26' in c['보호자에게 갈 글'] for c in row['카드']) for row in mine)}/{len(mine)}")

print("\n다시 손본 답이 어떻게 됐나 (맞음 / 못 함 / 틀림)")
for mark in ("검사 뒤 다시 씀", "한 번 더 찾음"):
    for arm in ARMS:
        part = [row for row in of(ROWS, arm) if row[mark]]
        print(f"  {mark} · {arm}: {len(part)}번", [sum(row["판정"] == v for row in part) for v in ("맞음", "못 함", "틀림")])

print("\n답 시간 가운데 값(초), AI 호출 평균")
for arm in ARMS:
    part = of(ROWS, arm)
    print(f"  {arm}: {median(row['초'] for row in part):.1f}초, {mean(row['AI 호출'] for row in part):.2f}번")

print("\n문항마다 못 함 / 틀림 (전, 규칙만, 다시 찾기. 16번 중)")
for key in sorted(GROUP):
    mine = [row for row in ROWS if row["번호"] == key]
    counts = [[sum(row["판정"] == v for row in of(mine, arm)) for arm in ARMS] for v in ("못 함", "틀림")]
    if any(map(any, counts)):
        print(f"  {key}: {counts[0]} / {counts[1]}")
