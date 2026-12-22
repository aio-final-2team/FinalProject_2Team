"""[TEST] A 모의 접수에서도 날짜 충돌은 담임 확인을 요청한다."""
from dataclasses import replace
from datetime import datetime

import pytest

from app.core import config
from app.core.schedule import KST
from app.mock import documents, seed, store


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_mock_pending_notice_keeps_calendar_and_requests_teacher(_reset_store, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    monkeypatch.setattr(store, "now", lambda: datetime(2026, 12, 17, 13, tzinfo=KST))
    director = store.get_user(seed.DIRECTOR)

    def upload(body, kind):
        return documents.upload(director, "[TEST] 행사.txt", body.encode(), kind, "all",
                                [seed.CLASS_STAR], store.now().date(), None)

    schedule, _ = upload("- 별빛체험: 2026-12-25\n- 하늘체험: 2026-12-24", "schedule")
    body = "- 별빛체험: 2026-12-24\n- 하늘체험: 2027-01-25"
    notice, created = upload(body, "notice")
    assert created and upload(body, "notice") == (notice, False)
    assert schedule.status == "active" and schedule.supersedes_id is None
    alerts = [n for n in store.state().notifications.values() if str(notice.id) in (n.body or "")]
    if design == "legacy":
        assert notice.status == "active" and not documents.view(notice)["conflicts"]
        assert not alerts
        assert not [r for r in store.state().agent_reviews.values() if r["source_id"] == str(notice.id)]
        return
    assert notice.status == "conflict_pending" and len(documents.view(notice)["conflicts"]) == 2
    assert len(alerts) == 2
    assert all(n.recipient_id == seed.TEACHER and n.kind == "needs_info" for n in alerts)
    reviews = [r for r in store.state().agent_reviews.values() if r["source_id"] == str(notice.id)]
    assert len(reviews) == 2 and all("H1" in r["holds"] for r in reviews)
    assert all(sum(name in n.body for n in alerts) == 1 for name in ("별빛체험", "하늘체험"))
    assert all(day in " ".join(n.body for n in alerts) for day in ("2026-12-24", "2026-12-25", "2027-01-25"))
