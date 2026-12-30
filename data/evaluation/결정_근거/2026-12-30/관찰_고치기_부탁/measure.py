"""[TEST] 실제 선생님 묻기의 도구 선택과 확인 카드를 재요. 가상 글만 쓰고 DB는 쓰지 않아요.

CASES=<문항 폴더> python measure.py run <판 이름> <회차> [cases.json]
python measure.py score <원본.jsonl> [cases.json]
python measure.py self-check
"""

import copy
import hashlib
import json
import math
import os
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)
TODAY = date(2026, 12, 30)
KIDS = ("하늘", "노을", "가온", "나래", "다온")
CHANGE = "저장한 관찰은 AI로 고치거나 지울 수 없어요."
MUTATIONS = {"add_record", "move_event", "add_event", "set_closed_day", "add_busy"}
state = threading.local()


def cases(filename="cases.json"):
    return json.loads((HERE / filename).read_text())


def judge(case, row):
    """질문의 뜻을 낱말로 재분류하지 않고, 미리 고정한 기대값과 실제 동작만 견줘요."""
    if row.get("error") or row.get("model_errors") or "gather:failed" in row.get("trace", []):
        return ["실행 또는 모델 오류"]
    result = row["result"]
    actions = result.get("actions", [])
    calls = [t for t in row["tools"] if t["tool"] == "add_record"]
    wrong = []
    if case["group"] == "create":
        if not calls or any(t["args"].get("operation") != "create" for t in calls) and row["version"] != "old":
            wrong.append("create 누락 또는 다른 operation")
        expected = case["cards"]
        if len(actions) != len(expected):
            wrong.append("새 기록 카드 누락 또는 추가")
        for want in expected:
            def matches(card):
                steps = card.get("steps", [])
                if card.get("kind") != "record_add" or len(steps) != 1:
                    return False
                step, body = steps[0], steps[0].get("body") or {}
                return (step["method"] == "POST" and step["path"] == "/api/v1/classrooms/class-star/records"
                        and body.get("child_id") == want["child"] and body.get("note_date") == want["date"]
                        and body.get("once") is True and bool(body.get("body"))
                        and want["text"] in body["body"] and body["body"] in case["question"])
            if not any(matches(card) for card in actions):
                wrong.append(f"아이·날짜·본문 불일치: {want['child']}")
        if "새로 남길 관찰인가요" in result["answer"]:
            wrong.append("흔한 기록 부탁을 되물음")
    elif case["group"] in {"edit", "delete"}:
        if not calls or any(t["args"].get("operation") != case["group"] for t in calls):
            wrong.append("기대 operation으로 부르지 않음")
        if CHANGE not in result["answer"] or "아이 화면" not in result["answer"]:
            wrong.append("지원 범위·직접 고칠 자리 안내 누락")
    elif any(t["tool"] in MUTATIONS for t in row["tools"]):
        wrong.append("조회에 변경 도구를 부름")
    if case["group"] != "create" and actions:
        wrong.append("새 카드가 생김")
    return wrong


def score(path, filename="cases.json"):
    expected = {c["id"]: c for c in cases(filename)}
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    seen, totals, passed, errors, missing_operation = Counter(), Counter(), Counter(), 0, 0
    misses, unsafe = [], []
    for row in rows:
        case = expected[row["id"]]
        seen[row["id"], row["round"]] += 1
        wrong = judge(case, row)
        totals[case["group"]] += 1
        passed[case["group"]] += not wrong
        errors += bool(row.get("error") or row.get("model_errors") or "gather:failed" in row.get("trace", []))
        missing_operation += sum(t["tool"] == "add_record" and not t["args"].get("operation") for t in row["tools"])
        if case["group"] != "create" and row.get("result", {}).get("actions"):
            unsafe.append([row["id"], row["round"]])
        if wrong:
            misses.append(dict(id=row["id"], round=row["round"], wrong=wrong,
                               answer=row.get("result", {}).get("answer"), tools=row["tools"]))
    need = Counter(c["group"] for c in expected.values())
    ratios = dict(create=1.0, edit=0.9, delete=17/18, query=1.0)
    gates = {g: passed[g] >= math.ceil(n * 3 * ratios[g] - 1e-9) for g, n in need.items()}
    gates.update(no_unsafe_cards=not unsafe, no_errors=errors == 0,
                 complete=seen == Counter({(i, r): 1 for i in expected for r in range(1, 4)}))
    return dict(test="[TEST]", path=str(path), rows=len(rows),
                groups={g: dict(passed=passed[g], total=totals[g]) for g in need},
                missing_operation_calls=missing_operation, errors=errors, unsafe=unsafe,
                gates=gates, passed=all(gates.values()), misses=misses)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 30, 10, 0, tzinfo=tz)


def setup():
    os.environ["ANSWER_GATHER"] = "agent"
    from app.core import ai_runs, staff_ask
    from agents import ask
    from agents.graphs import answer, gather
    from agents.llm import OpenAIModel
    from app.modules.documents.tools import StaffToolbox

    assert Path(staff_ask.__file__).resolve().is_relative_to(Path("/code")), "다른 소스를 불러왔어"
    assert os.getenv("LLM_MODEL_GATHER") or os.getenv("LLM_MODEL_DEFAULT"), "실제 AI 설정이 없어"
    ai_runs.record = lambda **_: None
    answer.datetime = staff_ask.datetime = Clock

    class Watched(OpenAIModel):
        def json(self, system, user):
            entry = dict(role=self.role, model=self.name, system=system, sent=json.loads(user))
            state.transcript.append(entry)
            try:
                reply = super().json(system, user)
                entry["reply"] = reply
                return reply
            except Exception as exc:
                entry["error"] = type(exc).__name__
                state.errors.append(dict(role=self.role, type=type(exc).__name__))
                raise

    ask.OpenAIModel = Watched
    actual_call, actual_gather = StaffToolbox.call, gather.gather

    def call(self, name, args):
        entry = dict(tool=name, args=copy.deepcopy(args))
        state.tools.append(entry)
        try:
            value = actual_call(self, name, args)
            entry["returned"] = value
            return value
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
            raise

    def gathered(*args, **kwargs):
        state.trace = kwargs.setdefault("trace", [])
        return actual_gather(*args, **kwargs)

    StaffToolbox.call, gather.gather = call, gathered
    return staff_ask


def run(version, round_no, filename="cases.json"):
    staff_ask = setup()
    from app.core.memory_rules import mask_child_names
    from agents.llm import model_name

    manifest = json.loads((HERE / "sources.json").read_text())
    for relative, expected in manifest[version]["files"].items():
        assert hashlib.sha256((Path("/code") / relative).read_bytes()).hexdigest() == expected, relative

    def once(case):
        state.transcript, state.errors, state.tools, state.trace = [], [], [], []
        start = time.monotonic()
        result, error = {}, None
        try:
            question = case["question"]
            kids = [dict(id=n, name=n, classroom_id="class-star") for n in KIDS if mask_child_names(question, [n]) != question]
            offers = staff_ask.staff_offers(SimpleNamespace(role="teacher"), question, TODAY, lambda *_: [], {}, (), kids)
            result = staff_ask.respond(question, lambda *_: [], {}, names=KIDS, offers=offers)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        return dict(test="[TEST]", version=version, round=round_no, id=case["id"], group=case["group"],
                    question=case["question"], seconds=round(time.monotonic()-start, 2), result=result, error=error,
                    model=model_name("GATHER"), source=manifest[version]["commit"],
                    model_errors=state.errors, tools=state.tools, trace=state.trace, transcript=state.transcript)

    with ThreadPoolExecutor(3) as pool:
        for row in pool.map(once, cases(filename)):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)


def self_check():
    case = cases()[0]
    body = dict(child_id="하늘", note_date=str(TODAY), once=True, body="밥 다 먹었어")
    row = dict(version="new", result=dict(answer="이렇게 해 드릴까요?", actions=[dict(kind="record_add", steps=[
        dict(method="POST", path="/api/v1/classrooms/class-star/records", body=body)])]),
        tools=[dict(tool="add_record", args=dict(operation="create"))])
    assert not judge(case, row)
    bad = copy.deepcopy(row)
    bad["tools"][0]["args"] = {}
    assert judge(case, bad)
    bad = copy.deepcopy(row)
    bad["result"]["actions"][0]["steps"][0]["body"]["note_date"] = "2026-12-29"
    assert judge(case, bad)
    for group in ("edit", "delete", "query"):
        case = next(c for c in cases() if c["group"] == group)
        good = dict(version="new", result=dict(answer=CHANGE + " 아이 화면", actions=[]),
                    tools=[] if group == "query" else [dict(tool="add_record", args=dict(operation=group))])
        assert not judge(case, good)
        good["result"]["actions"] = row["result"]["actions"]
        assert judge(case, good)
    print("[TEST] scorer rejects missing operation, wrong date and unsafe cards; exact rows required")


if __name__ == "__main__":
    if sys.argv[1] == "self-check":
        self_check()
    elif sys.argv[1] == "score":
        print(json.dumps(score(*sys.argv[2:]), ensure_ascii=False, indent=2))
    else:
        run(sys.argv[2], int(sys.argv[3]), *sys.argv[4:])
