"""저장된 결과를 다시 세어요: python score.py"""
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).parent


def rows(name):
    return [json.loads(line) for line in (HERE / name).read_text(encoding="utf-8").splitlines()]


def again(items):
    return sum(bool(r["다시_읽은_판정_틀림"]) for r in items) if items[0]["판"] in ("#659 전", "고치기 전", "후") else "-"


groups = defaultdict(list)
for row in rows("문의별.jsonl"):
    groups[row["묶음"], row["판"]].append(row)
for (group, version), items in groups.items():
    print(f"{group} · {version}: {len(items)}번 중 빈 카드 {sum(r['빈_카드'] for r in items)}"
          f", 권한 밖 안내 {sum(r['권한_밖_안내'] for r in items)}, 다시 쓴 답 {sum(r['다시_쓴_횟수'] > 0 for r in items)}"
          f", 틀림 판정 AI {sum(bool(r['판정_틀림']) for r in items)} · 다시 읽음 {again(items)}"
          f", 답 시간 가운데 값 {median(r['초'] for r in items)}초")
checks = defaultdict(Counter)
for row in rows("검사별.jsonl"):
    checks[row["묶음"]][row["판"]] += row["걸림"]
    checks[row["묶음"]][row["판"], "번"] += 1
for group, count in checks.items():
    print(group, {version: f"{count[version]}/{count[version, '번']}" for version in ("고치기 전", "후")})
