"""[TEST] 보호자가 이어 쓴 글이 앞 질문을 거둔 것인지 실제 AI로 읽고, 거둔 질문에 초안이 또 생기는지 재요.

지어낸 글만 쓰고 DB는 쓰지 않아요. 저장소 최상위에서:
  OPENAI_API_KEY=... PYTHONPATH=.:apps/api python measure.py 3 > raw/after.jsonl
채점: python measure.py score raw/before.jsonl raw/after.jsonl
AI가 답하지 못한 것은 틀린 것과 따로 세요.
"""
import json
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from types import SimpleNamespace

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)
TODAY = date(2026, 12, 30)
AT_ONCE = 3  # 같은 AI를 쓰는 다른 시험을 막지 않게 세 개씩만 불러요
NORMAL = dict(risk_level="normal", risk_category=None, urgency="normal", intent="ask", child_info=None, out_of_scope_kind=None)


def dialogue(case):
    """앱이 DB에서 읽어 만드는 것과 같은 대화. 앞 질문은 카드가 새 글에 밀려 닫힌 채 이어 받는 질문이고, 상담은 담임에게 남긴 부탁이에요."""
    from app.modules.requests import supervisor

    talk = [("parent", " ".join(q for _, q in case["asks"])), *(("teacher", t) for t in case["talk"]), ("parent", case["last"])]
    messages = [dict(id=i, body=body, sender_role=role) for i, (role, body) in enumerate(talk, 1)]
    rows = [dict(id=f"ask-{no}", work_type=kind, evidence_start=(a := messages[0]["body"].index(q)), evidence_end=a + len(q), flags=NORMAL,
                 promised=bool(case["talk"]), unfinished=False) for no, (kind, q) in enumerate(case["asks"], 1)]
    carried = [row for row in rows if row["work_type"] == "inquiry"]
    body = supervisor.Dialogue(messages, None, carried, 1)
    body.asks = [dict(row, consultation_spans=None) for row in rows if row["work_type"] == "consultation"]
    if hasattr(supervisor, "waiting_questions"):
        body.asks += supervisor.waiting_questions(body, carried)
    return body


def read(case):
    from agents.graphs.role_tools import SourceClassifier
    from app.core.memory_context import dialogue_window
    from app.modules.orchestration.entry import _Run
    from app.modules.requests import supervisor
    from app.modules.requests.requests import mixed_items

    body, run = dialogue(case), object.__new__(_Run)
    run.event, run.body, run.plan = SimpleNamespace(request_type="inquiry", scope=SimpleNamespace(today=TODAY)), body, {}
    who = dict(role="학부모(이 요청을 낸 보호자)", today=TODAY, child="채온", classroom="별빛반", age_group=4)
    proposal = supervisor.classify_request("inquiry", dialogue_window(supervisor.safe_body(body))[1],
                                           SourceClassifier(run, "inquiry", TODAY), TODAY, who)
    whole, pieces = mixed_items("inquiry", body, proposal)
    gone = supervisor.let_go("inquiry", body, proposal, whole, pieces) if hasattr(supervisor, "let_go") else {}
    if pieces:
        pieces = supervisor.with_carried("inquiry", body, whole, pieces)
    else:
        whole, pieces = supervisor.classify_items("inquiry", body, SimpleNamespace(json=lambda *_: proposal))
    closed = supervisor.closed_asks(body, proposal, whole, pieces, *([gone] if hasattr(supervisor, "let_go") else []))
    return dict(closed={key.removeprefix("ask-"): why for key, why in closed.items()}, urgency=whole["urgency"], risk=whole.get("risk_level"),
                pieces=[dict(kind=job, text=body[a:b], new=a >= body.latest_start, intent=fields.get("intent")) for job, (a, b), fields in pieces],
                said={key: proposal.get(key) for key in ("withdrawn", "changed", "intent")})


def run(job):
    case, turn = job
    start, result = time.monotonic(), {}
    try:
        result = read(case)
    except Exception as error:  # noqa: BLE001 - 답을 못 받은 것으로 따로 세요
        result = dict(error=f"{type(error).__name__}: {str(error)[:160]}")
    return dict(id=case["id"], turn=turn, seconds=round(time.monotonic() - start, 2), **result)


def judge(case, row):
    """어긋난 것들. 빈 목록이면 맞은 거예요."""
    wrong = []
    closed, want = {int(no) for no in row["closed"]}, set(case["close"])
    if want - closed:
        wrong.append("거둔 질문에 초안이 또 생김" if any(case["asks"][no - 1][0] == "inquiry" for no in want - closed) else "거둔 상담이 남음")
    if closed - want:
        wrong.append("기다리는 질문을 닫음" if any(case["asks"][no - 1][0] == "inquiry" for no in closed - want) else "바라는 상담을 닫음")
    fresh = [p for p in row["pieces"] if p["new"] and p["kind"] == "inquiry" and p["intent"] == "ask"]
    if case["drafts"] is not None and bool(fresh) != bool(case["drafts"]):
        wrong.append("새 글에 필요 없는 초안" if fresh else "새 질문에 초안이 없음")
    if any(not any(word in p["text"] and p["kind"] in kinds for p in row["pieces"]) for word, kinds in case["new"]):
        wrong.append("새 부탁을 잃음")
    return wrong


def score(*paths):
    cases = {c["id"]: c for c in json.loads((HERE / "cases.json").read_text())}
    per = []
    for path in paths:
        rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
        lost, kinds, groups, right, shown = [r for r in rows if "error" in r], Counter(), defaultdict(list), defaultdict(list), Counter()
        for r in (r for r in rows if "error" not in r):
            case = cases[r["id"]]
            wrong = judge(case, r)
            groups[case["group"]].append(not wrong)
            right[r["id"]].append(not wrong)
            kinds.update(wrong)
            if wrong:
                shown[r["id"], case["last"], " · ".join(wrong), json.dumps(r["said"], ensure_ascii=False)] += 1
        per.append(right)
        seconds = sorted(r["seconds"] for r in rows)
        print(f"== {path} · {len(rows)}번 · AI가 답하지 못함 {len(lost)} · 가운데 {seconds[len(seconds) // 2]}초", *sorted({r["error"] for r in lost})[:3])
        for group, oks in groups.items():
            print(f"{group}: {sum(oks)}/{len(oks)}")
        print("어긋난 것:", dict(kinds))
        for key, n in sorted(shown.items()):
            print("  틀림", n, *key, sep=" | ")
    if len(per) == 2:
        old, new = per
        worse = [i for i in old if i in new and all(old[i]) and sum(new[i]) * 2 < len(new[i])]
        print("원래 다 맞다가 절반 넘게 틀린 문항:", len(worse), worse)


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(*sys.argv[2:])
        sys.exit()
    from contextlib import nullcontext

    from app.core import ai_runs
    from app.modules.requests import audit, supervisor

    ai_runs.record = lambda **_: None
    audit.incident_run = lambda *_, **__: nullcontext()
    supervisor.request_model = lambda _: supervisor.SupervisorModel(None, [], target=dict(child_id="child-1", child_name="채온"), classroom="별빛반")
    assert os.getenv("LLM_MODEL_SUPERVISOR"), "실제 AI 이름이 없으면 규칙만 재게 돼요"
    jobs = [(c, t) for c in json.loads((HERE / "cases.json").read_text()) for t in range(1, int(sys.argv[1]) + 1)]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for row in pool.map(run, jobs):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
