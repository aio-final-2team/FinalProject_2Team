"""[TEST] 문의 글을 AI가 나눈 결과 하나에 '코드로 상담을 더 쪼개는 함수'를 붙인 것(before)과 뺀 것(after)을 나란히 센다. DB 없이 돈다.

함수를 지우기 전 코드(345b4dd1b)의 저장소 최상위에서 돌린다. 지시문은 앞뒤가 같아 AI 답은 한 번만 받는다.
OPENAI_API_KEY=... PYTHONPATH=.:apps/api python <이 파일> run 3   # 글마다 3번
python <이 파일> score   # 저장된 results.json 채점(모델 호출 없음)
"""
import json
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).parent
CASES = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
OUT = HERE / "results.json"
TODAY = date(2026, 12, 28)


def main(reps):
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("OPENAI_API_KEY가 없어요")
    os.environ.setdefault("LLM_MODEL_SUPERVISOR", "gpt-6-luna")
    from agents.ask import About
    from agents.graphs.role_tools import SourceClassifier
    from app.modules.orchestration import entry
    from app.modules.requests import requests, supervisor
    supervisor.request_model = lambda event: supervisor.Door("분류", About())
    entry.audit.incident_run = lambda *a: nullcontext()

    def one(job):
        case, rep = job
        body = case["body"]
        r = object.__new__(entry._Run)
        r.plan, r.body = {}, body
        r.event = SimpleNamespace(request_type="inquiry", scope=SimpleNamespace(today=TODAY))
        planner = SourceClassifier(r, "inquiry", TODAY)
        proposal = supervisor.classify_request("inquiry", supervisor.safe_body(body), planner, TODAY, {})
        row = dict(id=case["id"], rep=rep, classified=bool(proposal))
        for name, p in (("before", supervisor.with_consultation("inquiry", body, proposal)), ("after", proposal)):
            whole, pieces = requests.mixed_items("inquiry", body, p)
            row[name] = [[work, body[a:b]] for work, (a, b), _ in pieces] or [["inquiry", body]]
        row["handoff"] = planner.handoff
        return row

    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(one, [(c, n) for n in range(1, reps + 1) for c in CASES]))
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    score()


def score():
    """합격선(재기 전에 적음): 뒤에서 부탁하지 않은 상담 0건, 진짜 상담 부탁을 놓친 건수가 앞보다 늘지 않음."""
    rows, made, lost, asks = json.loads(OUT.read_text(encoding="utf-8")), Counter(), Counter(), Counter()
    for case in CASES:
        for r in (r for r in rows if r["id"] == case["id"]):
            asks[case["want"]] += 1
            for name in ("before", "after"):
                n = sum(work == "consultation" for work, _ in r[name])
                if n and not case["want"]:
                    made[name] += 1
                if not n and case["want"]:
                    lost[name] += 1
                if bool(n) != case["want"]:
                    print("✗", name, case["id"], r["rep"], case["group"], "|", case["body"], "→", r[name], r["handoff"])
    print("분류 실패", sum(not r["classified"] for r in rows))
    print(f"부탁하지 않은 상담: 앞 {made['before']} → 뒤 {made['after']} / {asks[False]}")
    print(f"놓친 상담 부탁: 앞 {lost['before']} → 뒤 {lost['after']} / {asks[True]}")
    print("합격" if not made["after"] and lost["after"] <= lost["before"] else "불합격")


if __name__ == "__main__":
    score() if sys.argv[1] == "score" else main(int((sys.argv[2:] or ["3"])[0]))
