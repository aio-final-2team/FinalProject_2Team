"""답별.jsonl을 다시 세요. python score.py"""
import json
from pathlib import Path

HERE = Path(__file__).parent
rows = [json.loads(line) for line in (HERE / "답별.jsonl").read_text(encoding="utf-8").splitlines()]
for name in ("전", "후"):
    for kind in ("투약·귀가", "규정", "자료", "다른 업무"):
        part = [r for r in rows if r["판"] == name and r["갈래"] == kind]
        if part:
            right = sum(r["맞는_카드"] in r["연_카드"] if r["맞는_카드"] else not r["연_카드"] for r in part)
            print(name, kind, "맞게 감", right, "/", len(part))
