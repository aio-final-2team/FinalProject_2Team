"""[TEST] 행사 판단은 자료 맞춰 보기로 옮겼다. 옛 도구·재점검은 더 실행하지 않는다."""

from unittest.mock import MagicMock

import pytest

from agents.graphs.role_policy import ROLE_TOOLS, check_tool
from app.modules.orchestration import entry, review_actions


@pytest.mark.parametrize("role,job,tool", [("schedule", "event_check", "event_check"),
                                         ("reply", "correction", "schedule_read")])
def test_old_tools_are_not_exposed_or_callable(role, job, tool):
    assert tool not in ROLE_TOOLS[role]
    with pytest.raises(PermissionError):
        check_tool(role, job, tool, {})


def test_old_event_review_is_not_actionable():
    assert review_actions.active(dict(work_type="event_check")) is False


def test_retired_dispatch_does_not_call_old_incident_or_claim(monkeypatch):
    from contextlib import nullcontext

    conn = MagicMock()
    row = dict(id="[TEST]", source_kind="event_check", work_type="event_check", lease_until=None, attempt=0)
    conn.execute.return_value.mappings.return_value.one_or_none.return_value = row
    monkeypatch.setattr(entry, "transaction", lambda: nullcontext(conn))
    claim, incident = MagicMock(), MagicMock()
    monkeypatch.setattr(entry.store, "claim", claim)
    monkeypatch.setattr(entry, "_incident", incident)
    entry._run_dispatch_once(row["id"])
    assert not claim.called and not incident.called
