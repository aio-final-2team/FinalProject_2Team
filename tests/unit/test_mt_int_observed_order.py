"""기록(observed_model)은 가림 모델 바깥에서 감싼다. 기록 쪽은 원 입력을, 실제 모델은 가린 글만 받는다."""
import json

from agents.graphs import daily_note
from app.modules.memories import records
from app.modules.requests import graph_agent

SECRET = "[TEST] 다른아이이름"


class Real:
    role = "CHECKER"

    def __init__(self):
        self.seen = []

    def json(self, system, user):
        self.seen.append(user)
        return {"ok": True}


def trace_order(monkeypatch):
    order = []
    monkeypatch.setattr(records, "observe_input", lambda user: order.append(("observe", SECRET in user)))
    runs = []

    class Run:
        def __init__(self, feature, role):
            runs.append((feature, role))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(records, "ai_run", Run)
    return order, runs


def test_daily_note_observes_outside_mask(monkeypatch):
    order, runs = trace_order(monkeypatch)
    real = Real()
    real.observed = lambda masked: records.observed_model(masked, "daily_note", "checker")
    payload = dict(roster_names=["[TEST] 현재아이", SECRET])
    child = dict(display_name="[TEST] 현재아이")

    daily_note._ChildModel(real, payload, child).ask("규칙", {"memo": f"{SECRET}가 같이 놀았어요"})

    assert order == [("observe", True)]
    assert real.seen and SECRET not in real.seen[0]
    assert runs == [("daily_note", "checker")]


def test_request_graph_observes_outside_mask(monkeypatch):
    order, runs = trace_order(monkeypatch)
    real = Real()
    import agents.graphs.answer as answer_graph

    monkeypatch.setattr(answer_graph, "OpenAIModel", lambda role: real)
    req = dict(model_names=[SECRET], child_name="[TEST] 현재아이")

    model = graph_agent._masked(req, "CHECKER", observe=True)
    model.json("규칙", json.dumps({"body": f"{SECRET}와 다퉜어요"}, ensure_ascii=False))

    assert order == [("observe", True)]
    assert real.seen and SECRET not in real.seen[0]
    assert runs == [("reply", "checker")]
