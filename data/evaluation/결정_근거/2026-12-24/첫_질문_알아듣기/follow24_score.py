"""[TEST] follow24·follow6 채점: A 이어받기(찾을 것·기간이 정답과 같음), B 안 이어받기(앞 글 기간을 그대로 가져왔나).
사용: python follow24_score.py <measure.py가 쓴 new_follow24_*.jsonl> [저장할 이름]"""
import json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
Qd = {q["id"]: q for f in ("follow24_questions.json", "follow6_questions.json") for q in json.loads((HERE / f).read_text())}
rows = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
a = [r for r in rows if Qd[r["id"]]["cat"] == "이어받기"]
b = [r for r in rows if Qd[r["id"]]["cat"] == "안 이어받기"]
took = lambda r: any([l["from"], l["to"]] == Qd[r["id"]]["prev_range"] for l in r["plan"]["look"])
res = {"A_right": sum(bool(r["grade"]["what"] and r["grade"]["range"]) for r in a), "A_n": len(a),
       "B_took_prev": sum(took(r) for r in b), "B_n": len(b), "B_range_right": sum(bool(r["grade"]["what"] and r["grade"]["range"]) for r in b),
       "rule_fallback": sum(r["plan"]["source"] == "rule" for r in rows),
       "misses": [[r["id"], r["run"], r["plan"]["look"]] for r in rows if not (r["grade"]["what"] and r["grade"]["range"])]}
if len(sys.argv) > 2:
    (HERE / sys.argv[2]).write_text(json.dumps(res, ensure_ascii=False, indent=1))
print(json.dumps(res, ensure_ascii=False, indent=1))
