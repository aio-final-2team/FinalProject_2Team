"""저장된 결과를 다시 세어요: python score.py"""
import json
import random
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent


def rows(name):
    return [json.loads(line) for line in (HERE / name).read_text(encoding="utf-8").splitlines()]


groups = defaultdict(list)
for row in rows("문의별.jsonl"):
    groups[row["묶음"], row["판"]].append(row)
for (group, version), items in groups.items():
    print(f"{group} · {version}: {len(items)}번 중 빈 카드 {sum(r['빈_카드'] for r in items)}"
          f", 틀린 안내 {sum(r.get('판정_틀림', False) for r in items) if '판정_이유' in items[0] else '-'}"
          f", 다시 쓴 글 {sum(r['다시_쓴_횟수'] > 0 for r in items)}")
groups = defaultdict(list)
for row in rows("검사별.jsonl"):
    groups[row["묶음"], "문제 있는 초안" if row["문제_있음"] else "문제없는 초안", row["판"]].append(row)
for (group, kind, version), items in groups.items():
    print(f"{group} · {kind} · {version}: {len(items)}번 중 걸림 {sum(r['걸림'] for r in items)}")

# 같은 판을 다시 돌리기만 해도 틀린 안내가 얼마나 달라지나: 질문마다 네 번의 결과에서 되뽑아 192번 묶음 둘을 견준다.
wrong = defaultdict(lambda: defaultdict(list))
laps = defaultdict(int)
for row in rows("문의별.jsonl"):
    if "판정_틀림" in row:
        wrong[row["판"]][row["문항"]].append(row["판정_틀림"])
        laps[row["판"], row["회차"]] += row["판정_틀림"]
random.seed(1)
for version, questions in wrong.items():
    def total():
        return sum(sum(random.choices(results, k=4)) for results in questions.values())
    apart = sum(abs(total() - total()) >= 4 for _ in range(20000)) / 20000
    print(f"틀린 안내 · {version}: 한 바퀴씩 {[laps[version, lap] for lap in (1, 2, 3, 4)]}, 같은 판끼리도 4번 이상 차이 날 비율 {apart:.0%}")
