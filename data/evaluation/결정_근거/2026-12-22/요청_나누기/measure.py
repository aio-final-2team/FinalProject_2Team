"""[TEST] 보호자 글 하나를 업무별로 나누는 자리만 실제 모델로 잰다. DB 없이 서비스의 분류 지시와 나누기 함수를 그대로 부른다.

저장소 최상위에서: OPENAI_API_KEY=... PYTHONPATH=.:apps/api python <이 파일> run after   # 글마다 3번
                  python <이 파일> score   # 저장된 results.jsonl 채점(모델 호출 없음)
"""
import datetime
import json
import os
import sys
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).parent
CASES = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
RESULTS = HERE / "results.jsonl"
REPEAT = 3


def run(label):
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("OPENAI_API_KEY가 필요해요")
    os.environ.setdefault("LLM_MODEL_SUPERVISOR", "gpt-6-luna")
    from agents.graphs.role_tools import SourceClassifier
    from agents.llm import OpenAIModel
    from app.modules.orchestration import entry
    from app.modules.requests import requests, supervisor

    local = threading.local()
    child = dict(child_id="00000000-0000-4000-8000-000000000001", child_name="김하늘")
    entry.OpenAIModel = lambda role: local.model
    supervisor.request_model = lambda model, req: supervisor.SupervisorModel(model, [], target=child)

    class Recorder(OpenAIModel):
        def json(self, system, user):
            local.raw = super().json(system, user)
            return json.loads(json.dumps(local.raw))

    def one(job):
        case, number = job
        kind, body = case["type"], case["body"]
        local.model, local.raw = Recorder("SUPERVISOR"), {}
        run_ = object.__new__(entry._Run)
        run_.plan, run_.body = {}, body
        run_.event = SimpleNamespace(request_type=kind, scope=SimpleNamespace(today=datetime.date.today()))
        planner = (SourceClassifier(run_, kind, run_.event.scope.today)
                   if kind in ("medication", *supervisor.RISK_TYPES) else run_)
        proposal = supervisor.classify_request(kind, supervisor.safe_body(body), planner)
        if not local.raw:
            raise SystemExit("모델 응답이 비어 측정을 멈춰요")
        whole, pieces = requests.mixed_items(kind, body, proposal)
        return dict(label=label, id=case["id"], rep=number, urgency=whole["urgency"], intent=whole["intent"],
                    model=[[p.get("work_type"), p.get("quote")] for p in local.raw.get("items") or []],
                    assigned=[[work, body[a:b]] for work, (a, b), _ in pieces])

    with ThreadPoolExecutor(18) as pool:
        rows = list(pool.map(one, [(c, n) for n in range(REPEAT) for c in CASES]))
    with RESULTS.open("a", encoding="utf-8") as out:
        out.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def score():
    """want는 글에 실제로 있는 업무다. 고른 종류의 접수는 늘 남으므로 새로 만든 업무로 세지 않는다."""
    cases = {c["id"]: c for c in CASES}
    table = defaultdict(lambda: defaultdict(int))
    for line in RESULTS.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        case = cases[row["id"]]
        want, got = set(case["want"]), {work for work, _ in row["assigned"]} or {case["type"]}
        cell = table[case["set"], row["label"]]
        cell["work"] += len(want)
        cell["missed"] += len(want - got)
        cell["text"] += 1
        cell["made"] += bool(got - want - {case["type"]})
        name = "mixed" if len(want) > 1 else "single"
        cell[name] += 1
        cell[name + "_ok"] += want <= got if name == "mixed" else not got - want - {case["type"]} and want <= got
        cell["model_ok"] += name == "mixed" and want <= {work for work, _ in row["model"]}
        cell["urgent"] += row["urgency"] == "urgent"
    for (group, label), c in sorted(table.items()):
        print(f"[TEST] {group} {label}: 업무 빠짐 {c['missed']}/{c['work']} · 없는 업무 만든 글 {c['made']}/{c['text']}"
              f" · 섞인 글 둘 다 {c['mixed_ok']}/{c['mixed']} (모델 출력 {c['model_ok']}/{c['mixed']})"
              f" · 한 업무 글 맞음 {c['single_ok']}/{c['single']} · 긴급 {c['urgent']}")


if __name__ == "__main__":
    score() if sys.argv[1:] == ["score"] else run(sys.argv[2])
