import ast
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError

from app.core.errors import ApiError
from agents.llm import ModelError
from app.modules.daily_notes import day_close_tools


@pytest.fixture
def toolbox(monkeypatch):
    user = SimpleNamespace(id="teacher-1", org_id="org-1", role="teacher")
    events = []
    monkeypatch.setattr(day_close_tools, "_record_event", lambda *args, **kwargs: events.append(kwargs))
    box = day_close_tools.DayCloseToolbox(user, "class-1", date(2026, 12, 9), object())
    box._test_events = events
    return box


@pytest.mark.parametrize(
    "error,code,retryable",
    [
        (ApiError(403, "FORBIDDEN_ROLE"), "FORBIDDEN_ROLE", False),
        (ApiError(409, "INVALID_TRANSITION"), "INVALID_TRANSITION", False),
        (RuntimeError("database down"), "INTERNAL", False),
        (ModelError("timeout"), "UPSTREAM_UNAVAILABLE", True),
        (TimeoutError("timeout"), "UPSTREAM_UNAVAILABLE", True),
    ],
)
def test_tool_errors_are_returned_in_retry_contract(monkeypatch, toolbox, error, code, retryable):
    from app.modules.daily_notes import notes

    monkeypatch.setattr(toolbox, "_ready_photo_ids", lambda: ["11111111-1111-4111-8111-111111111111"])
    monkeypatch.setattr(notes, "suggest_activities", lambda *args: (_ for _ in ()).throw(error))
    result = toolbox.call("suggest_activities")
    assert result["ok"] is False
    assert result["error"]["code"] == code
    assert result["error"]["retryable"] is retryable


def test_sqlalchemy_failure_is_retryable_save_failed(monkeypatch, toolbox):
    from app.modules.daily_notes import notes

    failure = DBAPIError("statement", {}, RuntimeError("db"))
    monkeypatch.setattr(toolbox, "_ready_photo_ids", lambda: ["11111111-1111-4111-8111-111111111111"])
    monkeypatch.setattr(notes, "suggest_activities", lambda *args: (_ for _ in ()).throw(failure))
    result = toolbox.call("suggest_activities")
    assert result["error"]["code"] == "SAVE_FAILED"
    assert result["error"]["retryable"] is True


def test_start_drafts_without_confirmed_activity_does_not_call_notes(monkeypatch, toolbox):
    from app.modules.daily_notes import notes

    def forbidden(*args):
        raise AssertionError("notes.draft must not be called")

    monkeypatch.setattr(notes, "draft", forbidden)
    result = toolbox.call("start_drafts")
    assert result["ok"] is False
    assert result["error"]["code"] == "INVALID_STATE"


def test_suggestion_result_is_returned_without_writing_its_text_to_events(monkeypatch, toolbox):
    from app.core.note_activities import ActivitySuggestions, SuggestedActivity
    from app.modules.daily_notes import notes

    item = SuggestedActivity(candidate_id=uuid4(), title="놀이", text="민감할 수 있는 활동 문장", photo_ids=[], cover_photo_id=None, sources=["teacher_text"], confirmed=False)
    monkeypatch.setattr(notes, "suggest_activities", lambda *args: ActivitySuggestions(activities=[item], unused_photo_ids=[]))
    monkeypatch.setattr(toolbox, "_ready_photo_ids", lambda: ["11111111-1111-4111-8111-111111111111"])
    result = toolbox.call("suggest_activities")
    assert result["ok"] is True
    assert result["data"]["activities"][0]["text"] == "민감할 수 있는 활동 문장"
    assert toolbox._test_events[0]["action"] == "tool_called"
    assert "민감할 수 있는 활동 문장" not in str(toolbox._test_events[0]["detail"])
    assert toolbox._test_events[0]["detail"]["counts"]["activities_count"] == 1


def test_trace_id_uses_active_request_id(monkeypatch, toolbox):
    from app.core.request_id import active_trace_id
    from app.modules.daily_notes import notes

    token = active_trace_id.set("trace-from-request")
    try:
        monkeypatch.setattr(notes, "suggest_activities", lambda *args: {"activities": []})
        monkeypatch.setattr(toolbox, "_ready_photo_ids", lambda: ["11111111-1111-4111-8111-111111111111"])
        result = toolbox.call("suggest_activities")
    finally:
        active_trace_id.reset(token)
    assert result["trace_id"] == "trace-from-request"


def test_module_does_not_import_human_only_action_paths():
    path = Path(day_close_tools.__file__)
    tree = ast.parse(path.read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    assert not {"assign", "send", "publish"} & imported
    assert not any(token in path.read_text() for token in ("class_photos.assign", "notes.send", "class_photos.publish"))
