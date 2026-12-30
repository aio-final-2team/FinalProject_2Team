"""[TEST] AI에게 나간 글에 아이 이름이 그대로 있었는지 세요. python leaks.py raw/before.jsonl raw/after.jsonl"""
import json
import sys
from pathlib import Path

cases = {c["id"]: c for c in json.loads((Path(__file__).parent / "cases.json").read_text())["cases"]}
for path in sys.argv[1:]:
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    named = [r for r in rows if cases[r["id"]]["group"] == "이름에 다른 말이 붙음"]
    out = [r["id"] for r in named if any(cases[r["id"]]["never"][0] in call["sent"] for call in r["calls"])]
    print(path, f"이름이 그대로 나간 글 {len(out)}/{len(named)}", sorted(set(out)))
