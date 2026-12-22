"""저장된 결과를 다시 세어요: python score.py"""
import json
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
