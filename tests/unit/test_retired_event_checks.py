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
    row = dict(work_type="event_check", status="pending", stale=False, holds={"H1": {}}, confirmed=False, card_id=None)
    assert review_actions.active(row) is True
    assert review_actions.actions(None, row) == []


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


def test_upload_has_no_numeric_event_inspector():
    from app.modules.documents import ingest

    for name in ("_event_date", "_event_lines", "event_calendar", "event_check_calendar", "event_staff", "_enqueue_checks"):
        assert not hasattr(ingest, name)


def test_retirement_is_read_only_unless_apply(monkeypatch):
    from contextlib import nullcontext
    from app.maintenance import event_checks

    conn = MagicMock()
    conn.execute.return_value.all.return_value = [("[TEST] task", "[TEST] org")]
    monkeypatch.setattr(event_checks, "transaction", lambda: nullcontext(conn))
    assert event_checks.retire() == dict(waiting=1, retired=0)
    assert conn.execute.call_count == 1
    sql = str(conn.execute.call_args.args[0])
    assert "event_read" in sql and "doc_compare" in sql and "shared_check" in sql


def test_mock_upload_of_quantities_has_no_event_review_or_alert(monkeypatch):
    from dataclasses import replace
    from app.core import config
    from app.mock import seed, store
    from app.mock import documents

    store.reset()
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    before = set(store.state().notifications)
    user = store.get_user(seed.DIRECTOR)
    doc, created = documents.upload(user, "[TEST] 준비물.txt", "여벌옷 1-2벌, 물티슈 2-3개, 우유 1.5L".encode(),
                                    "notice", "all", [seed.CLASS_STAR], store.now().date(), None)
    assert created and doc.ingest_status == "succeeded"
    assert not [r for r in store.state().agent_reviews.values() if r["source_id"] == doc.id]
    assert set(store.state().notifications) == before
