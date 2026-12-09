import json

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from agents.graphs.day_close import FixtureDayCloseToolbox, build_graph, day_close_mode


class FakeModel:
    def __init__(self, answers):
        self.answers = iter(answers)

    def json(self, system, user):
        payload = json.loads(user)
        assert "child_names" not in payload
        return next(self.answers)


def run(answers, tools=None, mode="agent", initial=None):
    toolbox = tools or FixtureDayCloseToolbox()
    graph = build_graph(MemorySaver(), toolbox, FakeModel(answers), mode=mode)
    config = {"configurable": {"thread_id": "test"}}
    result = graph.invoke(initial or {"classroom_id": "class-1", "date": "2026-12-09"}, config)
    return graph, config, result, toolbox


def test_fixed_sequence_and_two_interrupts_resume():
    tools = FixtureDayCloseToolbox(photos=2, children=1)
    graph, config, first, _ = run([], tools=tools, mode="fixed")
    assert first["activities"] == ["가상 활동"]
    graph.invoke(Command(resume={"activities": ["confirmed"]}), config)
    third = graph.invoke(Command(resume={"reviewed": True}), config)
    assert third["mode"] == "fixed"
    assert [item["tool"] for item in third["trace"] if item["step"] == "tool"] == [
        "photo_status", "unresolved_faces", "suggest_activities", "start_drafts", "draft_status", "open_requests", "finish"
    ]


def test_model_cannot_call_forbidden_tools_or_other_class():
    tools = FixtureDayCloseToolbox()
    _, _, result, _ = run([{"calls": [{"tool": "send"}, {"tool": "photo_status", "args": {"classroom_id": "other"}}]}], tools)
    assert tools.executed == []
    assert any(x.get("ok") is False for x in result["trace"] if x["step"] == "tool")


def test_agent_wait_and_fallback_on_model_error():
    tools = FixtureDayCloseToolbox(processing=1)
    _, _, result, _ = run([{"calls": [{"tool": "wait"}]}, {"calls": [{"tool": "photo_status"}]}], tools)
    assert [x["tool"] for x in result["trace"] if x["step"] == "tool"][:2] == ["wait", "photo_status"]
    class Broken:
        def json(self, *_): raise ValueError("bad model")
    graph = build_graph(MemorySaver(), tools, Broken(), mode="agent")
    final = graph.invoke({"classroom_id": "class-1", "date": "2026-12-09"}, {"configurable": {"thread_id": "fallback"}})
    assert any(x.get("step") == "fallback" for x in final["trace"])


def test_start_drafts_rejected_until_confirmation_and_round_limit_finishes():
    tools = FixtureDayCloseToolbox(photos=1, children=1)
    _, _, result, _ = run([{"calls": [{"tool": "start_drafts"}]}] + [{"calls": [{"tool": "photo_status"}]}] * 9, tools)
    assert "start_drafts" not in tools.executed
    assert result["rounds"] <= 8
    assert result["review_items"]


def test_switch_defaults_off():
    assert day_close_mode({}) == "off"
    assert day_close_mode({"DAY_CLOSE": "agent"}) == "agent"
