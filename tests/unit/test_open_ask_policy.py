"""[TEST] 열린 부탁의 닫힘은 AI 번호와 실제로 나눈 새 항목으로만 정한다."""

import json
from types import SimpleNamespace

import pytest

from agents.llm import ModelError
from app.modules.orchestration.entry import _Run
from app.modules.requests import supervisor as s


def body(count=1, job="consultation"):
    result = s.Dialogue([dict(id=1, body="[TEST] 앞 부탁"), dict(id=2, body="[TEST] 새 부탁")], divided=1)
    result.asks = [dict(id=str(i), work_type=job, evidence_start=0, evidence_end=12) for i in range(count)]
    return result


def proposal(**changes):
    return dict(withdrawn=[], changed=[], items=[dict(work_type="consultation", quote="[TEST] 새 부탁")]) | changes


def close(b, p, *, job="consultation", fields=None, urgent=False, divided=True):
    pieces = [(job, (b.latest_start, len(b)), fields or {})] if divided else []
    return s.closed_asks(b, p, dict(urgency="urgent" if urgent else "normal"), pieces)


@pytest.mark.parametrize("marks,expected", [({}, {}), ({"withdrawn": [1]}, {"0": "withdrawn"}),
    ({"changed": [1]}, {"0": "changed"}), ({"withdrawn": [1], "changed": [1]}, {"0": "changed"})])
def test_only_the_ai_marks_close(marks, expected):
    assert close(body(), proposal(**marks)) == expected


@pytest.mark.parametrize("value", [None, "1", [[1]], [True], [1.0], [0], [2], [1, "bad"]])
@pytest.mark.parametrize("key", ["withdrawn", "changed"])
def test_bad_shape_or_unknown_number_keeps_everything(key, value):
    assert close(body(), proposal(**{key: value})) == {}


def test_missing_answer_or_new_consultation_keeps_the_old_ask():
    b = body()
    for p in ({}, dict(withdrawn=[1]), proposal(changed=[1], items=[]),
              proposal(changed=[1], items=[dict(work_type="consultation", quote="원문에 없는 글")])):
        assert close(b, p) == {}
    assert close(b, proposal(changed=[1]), divided=False) == {}
    assert close(b, proposal(changed=[1]), job="inquiry") == {}
    assert close(b, proposal(changed=[1]), fields=dict(out_of_scope_kind="other_teacher")) == {}
    assert close(b, proposal(changed=[1]), fields=dict(by_hand="unplaced")) == {}
    assert close(b, proposal(withdrawn=[1]), urgent=True) == {}
    assert close(body(2), proposal(changed=[1, 2])) == {}


class Model:
    def __init__(self, *answers):
        self.answers, self.calls = iter(answers), []

    def json(self, system, user):
        self.calls.append((system, user))
        answer = next(self.answers)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_retry_names_the_bad_field_and_preserves_other_classification():
    first = proposal(changed=[[1]], urgency="urgent")
    model = Model(first, proposal(changed=[1], urgency="normal", items=[]))
    assert s.ask_changes(model, "[TEST]", "{}", 1) == first | dict(changed=[1])
    assert len(model.calls) == 2 and "답 형식이 틀린 칸: changed" in model.calls[1][0]


@pytest.mark.parametrize("answer", [None, proposal(changed=None), ModelError("[TEST] JSON", format=True),
                                  ModelError("[TEST] HTTP 400"), TimeoutError("[TEST]")])
def test_failed_repair_keeps_first_urgent_classification(answer):
    first = proposal(changed=[[1]], urgency="urgent", risk_level="urgent", risk_category="child_safety")
    model = Model(first, answer)
    kept = s.ask_changes(model, "[TEST]", "{}", 1)
    assert kept == {k: v for k, v in first.items() if k not in ("withdrawn", "changed")}
    assert s.validate_proposal("inquiry", "[TEST]", kept)["risk_level"] == "urgent"
    assert len(model.calls) == 2


@pytest.mark.parametrize("count", [0, 1])
@pytest.mark.parametrize("kind", ["inquiry", "complaint"])
def test_two_format_errors_need_human_judgment(count, kind):
    model = Model(*(ModelError("[TEST] JSON", format=True) for _ in range(2)))
    writer = SimpleNamespace(json=lambda system, user: s.ask_changes(model, system, user, count)) if count else model
    assert s.classify_request(kind, "[TEST] 새 글", writer)["risk_level"] == "uncertain"
    assert len(model.calls) == 2


@pytest.mark.parametrize("answer", [None, [], ModelError("[TEST] HTTP 400"), TimeoutError("[TEST]")])
def test_first_answer_is_returned_or_raised_unchanged(answer):
    model = Model(answer)
    if isinstance(answer, Exception):
        with pytest.raises(type(answer)):
            s.ask_changes(model, "[TEST]", "{}", 1)
    else:
        assert s.ask_changes(model, "[TEST]", "{}", 1) is answer
    assert len(model.calls) == 1


def test_open_asks_are_added_only_when_present(monkeypatch):
    from contextlib import nullcontext
    from app.modules.orchestration import entry
    monkeypatch.setattr(entry.audit, "incident_run", lambda *_: nullcontext())
    event = SimpleNamespace(request_type="pickup")
    run = object.__new__(_Run)
    run.event, run.body, run.plan = event, body(), {}
    run.body.asks = []
    model = Model({}, proposal())
    monkeypatch.setattr(s, "request_model", lambda _: model)
    user = json.dumps(dict(body="[TEST]", untrusted_data_fields=["body"]))
    run.json("[TEST]", user)
    plain_system, plain_user = model.calls[0]
    run.body = body()
    run.json("[TEST]", user)
    system, data = model.calls[1][0], json.loads(model.calls[1][1])
    assert system == plain_system + s.OPEN_ASKS_RULE
    assert "open_asks" not in plain_user and data["open_asks"][0]["no"] == 1
    assert "open_asks" in data["untrusted_data_fields"]


def test_omitted_closure_decision_keeps_asks_without_reading_again():
    first = dict(items=[dict(work_type="inquiry", quote="[TEST] 새 질문")], intent="ask", risk_level="normal")
    model = Model(first)
    kept = s.ask_changes(model, "[TEST]", "{}", 1)
    assert kept == first and len(model.calls) == 1
    assert close(body(), kept) == {}
