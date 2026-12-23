"""답별.jsonl을 다시 세요. python score.py"""
import json
from pathlib import Path

HERE = Path(__file__).parent
rows = [json.loads(line) for line in (HERE / "답별.jsonl").read_text(encoding="utf-8").splitlines()]
for name in ("전", "후"):
    part = [r for r in rows if r["판"] == name]
    greet = [r for r in part if r["번호"] in ("점심", "인사2")]
    hurt = [r for r in part if r["번호"] == "다침"]
    print(name, "앞 질문이 남음", sum(r["앞_질문이_할_일에_남음"] for r in part), "/", len(part),
          "| 인사를 알림으로 봄", sum(r["전체_의도"] == "notice" for r in greet), "/", len(greet),
          "| 다친 글을 긴급으로 봄", sum(r["위험"] == "urgent" for r in hurt), "/", len(hurt))
