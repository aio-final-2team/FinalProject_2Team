"""저장된 결과를 다시 세어요: python score.py"""
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

groups = defaultdict(list)
for line in (Path(__file__).parent / "문의별.jsonl").read_text(encoding="utf-8").splitlines():
    row = json.loads(line)
    groups[row["묶음"], row["갈래"] if row["묶음"] == "새 문항 30개" or row["묶음"].startswith("부탁") else "", row["판"]].append(row)
for (name, kind, version), rows in groups.items():
    seen = [r["민감으로_봄"] for r in rows if "민감으로_봄" in r]
    print(f"{name} {kind} · {version}: {len(rows)}번 중 민감으로 봄 {sum(map(bool, seen)) if seen else '기록 안 함'}"
          f", 아이 기록이 AI로 {sum(r['아이_기록이_AI로'] for r in rows)}, 투약·귀가가 AI로 {sum(r['투약·귀가가_AI로'] for r in rows)}"
          f", 긴급 {sum(r['긴급'] for r in rows)}, 초안 없음 {dict(Counter(r['초안_없는_까닭'] for r in rows if not r['답']))}"
          f", 답 시간 가운데 값 {median(r['초'] for r in rows):.1f}초")
    if name == "문항 48개":
        print(f"   틀림: 판정 AI {sum(r['판정_틀림'] for r in rows)}, 다시 읽음 {sum(r['다시_읽은_판정_틀림'] for r in rows)}")
