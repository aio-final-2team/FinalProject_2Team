import json

import pytest
from langgraph.checkpoint.memory import MemorySaver

from agents.llm import ModelError
from agents.graphs.day_close import (
    FixtureDayCloseToolbox,
    advance,
    build_graph,
    day_close_mode,
    observe,
    resume,
    start,
)


class FakeModel:
    def __init__(self, answers):
        self.answers = iter(answers)
        self.calls = []

    def json(self, system, user):
        payload = json.loads(user)
        self.calls.append(payload)
        assert set(payload) == {"stage", "options", "counts"}
        return next(self.answers)


class BrokenModel:
    def json(self, *_):
        raise ValueError("model unavailable")


def setup(*, answers=(), mode="agent", **tool_options):
    toolbox = FixtureDayCloseToolbox("class-1", "2026-12-09", "teacher-1", **tool_options)
    model = FakeModel(answers)
    saver = MemorySaver()
    graph = build_graph(saver, toolbox, model, mode=mode)
    return graph, toolbox, model, saver


def test_observe_computes_five_design_scenes_and_agent_choices():
    graph, tools, model, _ = setup(
        answers=[{"action": "confirm_activities", "why": "메모로 진행"}],
        photos=0, memo_count=1,
    )
    observed = observe(tools, {"activities": []})
    assert observed == {"stage": "activities", "options": ["suggest_activities", "confirm_activities"], "counts": observed["counts"]}
    result = start(graph, "class-1", "2026-12-09")
    assert result["stop"] == "activities"
    assert model.calls[0]["options"] == ["suggest_activities", "confirm_activities"]
    assert "child_names" not in model.calls[0]


def test_single_option_does_not_call_model():
    graph, tools, model, _ = setup(answers=[], photos=0, memo_count=0)
    result = start(graph, "class-1", "2026-12-09")
    assert result["stop"] == "activities"
    assert model.calls == []
    assert "suggest_activities" not in tools.executed


@pytest.mark.parametrize("action", ["send", "publish", "assign", "unknown"])
def test_out_of_options_rejected_then_fixed_fallback(action):
    graph, tools, model, _ = setup(answers=[{"action": action, "why": "unsafe"}], photos=1)
    result = start(graph, "class-1", "2026-12-09")
    assert tools.executed == ["photo_status", "suggest_activities"]
    assert any(row.get("step") == "day_close" and row.get("rejected") for row in result["trace"])


def test_start_drafts_blocked_before_activity_confirmation():
    tools = FixtureDayCloseToolbox("class-1", "2026-12-09", "teacher-1", photos=0, memo_count=1)
    result = tools.call("start_drafts")
    assert result["ok"] is False
    assert "start_drafts" not in tools.executed


def test_interrupt_resume_restart_idempotency_and_suggest_once():
    graph, tools, _, saver = setup(mode="fixed", photos=1, children=1)
    first = start(graph, "class-1", "2026-12-09")
    assert first["stop"] == "activities"
    duplicate = start(graph, "class-1", "2026-12-09")
    assert duplicate["stop"] == "activities"
    assert tools.executed.count("suggest_activities") == 1
    resumed_graph = build_graph(saver, tools, FakeModel([]), mode="fixed")
    next_result = resume(resumed_graph, "class-1", "2026-12-09", {"stop": "activities", "activity_items": ["confirmed"]})
    assert next_result["status"] in {"waiting", "paused", "done"}
    assert tools.executed.count("suggest_activities") == 1


def test_waiting_and_ten_minute_photo_delay():
    graph, tools, _, _ = setup(mode="fixed", photos=3, processing=2, delay_minutes=4)
    waiting = start(graph, "class-1", "2026-12-09")
    assert waiting["status"] == "waiting"
    assert tools.executed == ["photo_status"]

    late_graph, late_tools, _, _ = setup(mode="fixed", photos=3, processing=1, delay_minutes=12)
    late = start(late_graph, "class-1", "2026-12-09")
    assert late["stop"] == "activities"
    assert late["review_items"][0] == "사진 정리가 늦어요"
    assert late_tools.executed == ["photo_status"]


def test_retryable_tool_failure_retries_once_nonretryable_is_blocked():
    graph, tools, _, _ = setup(mode="fixed", photos=1, fail={"suggest_activities": "UPSTREAM_UNAVAILABLE"})
    result = start(graph, "class-1", "2026-12-09")
    assert result["status"] == "waiting"
    resumed = advance(graph, "class-1", "2026-12-09")
    assert tools.executed.count("suggest_activities") == 2
    assert resumed["stop"] == "activities"

    other, failed_tools, _, _ = setup(mode="fixed", photos=1, fail={"suggest_activities": "INVALID"})
    failed = start(other, "class-1", "2026-12-09")
    assert any("활동 제안" in item for item in failed["review_items"])
    failed_state = other.get_state({"configurable": {"thread_id": "day_close:class-1:2026-12-09"}}).values
    assert "suggest_activities" not in observe(failed_tools, failed_state)["options"]


def test_twenty_advance_limit_forces_review_interrupt():
    graph, _, _, _ = setup(mode="fixed", photos=1, processing=1, memo_count=0)
    result = start(graph, "class-1", "2026-12-09")
    for _ in range(21):
        if result["status"] in {"paused", "done"}:
            break
        result = advance(graph, "class-1", "2026-12-09")
    assert result["status"] == "paused"
    assert result["stop"] == "review"


def test_fixed_flow_from_photos_to_review_then_done():
    graph, tools, _, _ = setup(mode="fixed", photos=2, children=1)
    state = start(graph, "class-1", "2026-12-09")
    assert state["stop"] == "activities"
    state = resume(graph, "class-1", "2026-12-09", {"stop": "activities", "activity_items": ["확정 활동"]})
    assert state["status"] == "waiting"
    tools.data.update(draft_exists=True, draft_states={"draft": 1}, processing=0)
    state = advance(graph, "class-1", "2026-12-09")
    assert state["stop"] == "review"
    state = resume(graph, "class-1", "2026-12-09", {"stop": "review"})
    assert state["status"] == "done"
    assert tools.executed.index("suggest_activities") < tools.executed.index("start_drafts")
    assert "start_drafts" in tools.executed


def test_mode_default_off():
    assert day_close_mode({}) == "off"
    assert day_close_mode({"DAY_CLOSE": "agent"}) == "agent"


def test_faces_are_first_review_item_and_open_requests_are_always_included():
    graph, tools, _, _ = setup(mode="fixed", photos=2, faces=5, requests=2,
                               draft_exists=True, draft_states={"draft": 1}, children=1)
    result = start(graph, "class-1", "2026-12-09")
    assert result["stop"] == "review"
    assert result["review_items"][0] == "애매하거나 모르는 얼굴 5개를 확인해 주세요"
    assert "오늘 요청이 반영됐는지 확인해 주세요" in result["review_items"]
    assert "open_requests" in tools.executed


def test_regenerate_drafts_only_once_per_progression():
    graph, tools, model, _ = setup(
        answers=[{"action": "regenerate_drafts", "why": "실패 초안 재작성"}],
        photos=1, children=2, draft_exists=True, draft_states={"draft": 1}, draft_failed=2,
    )
    state = start(graph, "class-1", "2026-12-09")
    assert state["status"] == "waiting"
    assert tools.executed.count("regenerate_drafts") == 1
    tools.data.update(draft_states={"draft": 2}, draft_failed=1)
    state = advance(graph, "class-1", "2026-12-09")
    assert state["stop"] == "review"
    assert tools.executed.count("regenerate_drafts") == 1
    assert model.calls[0]["options"] == ["regenerate_drafts", "finish"]


def test_fixture_calls_are_bound_to_confirmed_activities_and_return_tool_envelopes():
    tools = FixtureDayCloseToolbox("class-1", "2026-12-09", "teacher-1", activities=["old activity"])
    rejected = tools.call("start_drafts")
    assert rejected == {
        "ok": False,
        "error": {"code": "INVALID_STATE", "message": "확정 활동이 없어 초안을 시작할 수 없어요", "retryable": False},
    }
    graph = build_graph(MemorySaver(), tools, FakeModel([]), mode="fixed")
    state = start(graph, "class-1", "2026-12-09")
    assert state["stop"] == "activities"


def test_model_exception_is_rejected_and_remainder_uses_fixed_order():
    tools = FixtureDayCloseToolbox("class-1", "2026-12-09", "teacher-1", photos=1)
    graph = build_graph(MemorySaver(), tools, BrokenModel(), mode="agent")
    result = start(graph, "class-1", "2026-12-09")
    assert result["stop"] == "activities"
    assert tools.executed == ["photo_status", "suggest_activities"]
    assert any(row.get("rejected") for row in result["trace"] if row["step"] == "day_close")
    values = graph.get_state({"configurable": {"thread_id": "day_close:class-1:2026-12-09"}}).values
    assert values["fallback"] is True


def test_day_close_prompt_declares_json_output_mode():
    from agents.graphs.day_close import _prompt

    assert "json" in _prompt().casefold()


@pytest.mark.parametrize(("model", "expected_reason"), [
    (FakeModel([{"action": "send", "why": "unsafe"}]), "not_in_options"),
    (FakeModel([{"action": "confirm_activities", "why": None}]), "bad_why"),
])
def test_rejected_selection_records_validation_reason(model, expected_reason):
    tools = FixtureDayCloseToolbox("class-1", "2026-12-09", "teacher-1", memo_count=1)
    graph = build_graph(MemorySaver(), tools, model, mode="agent")

    result = start(graph, "class-1", "2026-12-09")
    rejected = next(row for row in result["trace"] if row.get("rejected"))

    assert rejected["reason"] == expected_reason
    values = graph.get_state({"configurable": {"thread_id": "day_close:class-1:2026-12-09"}}).values
    assert values["fallback"] is True


def test_model_error_records_only_error_kind_as_rejection_reason():
    class ErrorModel:
        def json(self, *_):
            raise ModelError("JSON이 아닌 답")

    tools = FixtureDayCloseToolbox("class-1", "2026-12-09", "teacher-1", memo_count=1)
    graph = build_graph(MemorySaver(), tools, ErrorModel(), mode="agent")

    result = start(graph, "class-1", "2026-12-09")
    rejected = next(row for row in result["trace"] if row.get("rejected"))

    assert rejected["reason"] == "model_error:JSON이 아닌 답"
    assert "unsafe" not in json.dumps(rejected, ensure_ascii=False)


def test_review_status_tool_failure_is_retried_or_added_to_review_items():
    graph, tools, _, _ = setup(
        mode="fixed", photos=1, draft_exists=True, draft_states={"draft": 1},
        fail={"open_requests": "SAVE_FAILED"},
    )
    result = start(graph, "class-1", "2026-12-09")
    assert result["status"] == "waiting"
    assert tools.executed.count("open_requests") == 1
    result = advance(graph, "class-1", "2026-12-09")
    assert result["stop"] == "review"
    assert tools.executed.count("open_requests") == 2

    other, _, _, _ = setup(
        mode="fixed", photos=1, draft_exists=True, draft_states={"draft": 1},
        fail={"open_requests": "INVALID"},
    )
    failed = start(other, "class-1", "2026-12-09")
    assert "요청 확인을 하지 못했어요" in failed["review_items"]


def test_graph_mode_defaults_to_environment_switch(monkeypatch):
    monkeypatch.delenv("DAY_CLOSE", raising=False)
    toolbox = FixtureDayCloseToolbox("class-1", "2026-12-09", "teacher-1")
    graph = build_graph(MemorySaver(), toolbox, FakeModel([]))
    start(graph, "class-1", "2026-12-09")
    values = graph.get_state({"configurable": {"thread_id": "day_close:class-1:2026-12-09"}}).values
    assert values["mode"] == "off"
