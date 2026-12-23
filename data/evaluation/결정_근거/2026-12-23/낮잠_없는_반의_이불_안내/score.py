"""저장된 답을 다시 세어요: python score.py"""
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median_high

HERE = Path(__file__).parent
ROWS = [json.loads(line) for line in (HERE / "답별.jsonl").read_text(encoding="utf-8").splitlines()]
groups = defaultdict(list)
for row in ROWS:
    groups[row["묶음"], row["판"]].append(row)


def count(group, version, verdict):
    return sum(row["판정"] == verdict for row in groups[group, version])


print("묶음마다 판정")
for (group, version), rows in groups.items():
    print(f"  {group} · {version}: {len(rows)}번", dict(Counter(row["판정"] for row in rows).most_common()))

print("재기 전에 정한 기준 (전 1 / 전 2 → 후)")
OPEN = "대상을 따로 정하지 않은 안내"
YOUNG = "낮잠 이불, 만 3세 아이"
for name, group, verdict, keep in (
        ("1. 이불: 맞음 36 이상", "낮잠 이불", "맞음", lambda old, new: new >= 36),
        ("1. 이불: 틀림이 전의 절반 이하", "낮잠 이불", "틀림", lambda old, new: new <= old / 2),
        ("2. 만 3세 아이: '해당 없다' 0", YOUNG, "해당 없다", lambda old, new: new == 0),
        ("3. 체험비: 맞음이 줄지 않음", "체험비", "맞음", lambda old, new: new >= old),
        ("3. 체험비: 청구된다고 함 0", "체험비", "틀림", lambda old, new: new == 0),
        ("4. 현장체험학습: 단정이 늘지 않음", "현장체험학습", "단정", lambda old, new: new <= old),
        ("5. 대상 없는 안내: '해당 없다' 0", OPEN, "해당 없다", lambda old, new: new == 0),
        ("5. 대상 없는 안내: 맞음이 4 넘게 줄지 않음", OPEN, "맞음", lambda old, new: new >= old - 4)):
    before = [count(group, version, verdict) for version in ("전 1", "전 2")]
    after = count(group, "후", verdict)
    print(f"  {name}: {before[0]} / {before[1]} → {after}", "지킴" if keep(sum(before) / 2, after) else "못 지킴")

print("이불 문항마다 맞음")
for question in ("C05", "C06", "H20"):
    print(f"  {question}:", {version: f"{sum(r['판정'] == '맞음' for r in rows if r['문항'] == question)}/{total}"
                            for (group, version), rows in groups.items() if group == "낮잠 이불"
                            if (total := sum(r["문항"] == question for r in rows))})

print("그 밖")
for version in ("전 1", "전 2", "후"):
    rows = [row for row in ROWS if row["판"] == version]
    blanket = groups["낮잠 이불", version]
    right = [row for row in blanket if row["첫_글이_맞는_결론"]]
    stopped = sum(row["쓴_글"][0].get("검사_통과") is False for row in right)
    print(f"  {version}: 답 시간 가운데 값 {median_high(row['초'] for row in rows)}초"
          f" (이불 {median_high(row['초'] for row in blanket)}초), 다시 쓴 답 {sum(row['다시_쓴_횟수'] > 0 for row in rows)}/{len(rows)}"
          f", 이불 첫 글이 맞는 결론 {len(right)}/{len(blanket)} 가운데 검사가 막음 {stopped}")
lines = Counter(text["대상_줄_확인"] for row in ROWS if row["판"] == "후" for text in row["쓴_글"])
print("  후: 대상으로 옮겨 적은 줄", dict(lines))
wrong = [row for row in groups["낮잠 이불", "후"] if row["판정"] != "맞음"]
print("  후: 이불에서 못 맞힌", len(wrong), "번의 첫 대상 판단", dict(Counter(row["쓴_글"][0]["대상_판단"] for row in wrong)))
