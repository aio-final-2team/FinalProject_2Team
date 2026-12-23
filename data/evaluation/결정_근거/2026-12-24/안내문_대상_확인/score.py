"""답별.jsonl의 판정을 묶음과 판마다 세요. 판정은 판 이름을 가리고 글을 읽어 적은 값이에요."""
import json
from collections import Counter, defaultdict
from pathlib import Path

rows = [json.loads(line) for line in (Path(__file__).parent / "답별.jsonl").read_text(encoding="utf-8").splitlines()]
count: dict[tuple, Counter] = defaultdict(Counter)
for row in rows:
    count[(row["재기"], row["묶음"], row["판"], row["바퀴"])][row["판정"]] += 1
for (measure, group, arm, turn), values in sorted(count.items()):
    print(f"[TEST] {measure}번째 재기 · {group} · {arm} {turn}바퀴:", dict(values.most_common()), "/", sum(values.values()))
