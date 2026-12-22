"""[TEST] 모의 문서도 A에서만 행사별 검토와 교사 알림을 만든다."""
from dataclasses import replace
from datetime import datetime

import pytest

from app.core import config
from app.core.schedule import KST
from app.mock import agent_reviews, documents, seed, store


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_mock_review_per_event(_reset_store, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    director = store.get_user(seed.DIRECTOR)

    def upload(body):
        return documents.upload(director, "[TEST] 행사.txt", body.encode(), "notice", "all",
                                [seed.CLASS_STAR], store.now().date(), None)

    body = "- 겨울축제: 2026-12-23(수)\n- 봄축제: 2027-03-10"
    doc, created = upload(body)
    assert created and upload(body) == (doc, False)
    missing, _ = upload("[TEST] 행사 일정 미정")
    items = agent_reviews.listing(director, None, None, 1, 100)["items"]
    reviews = [r for r in items if r["target"]["source_id"] == str(doc.id)]
    alerts = [n for n in store.state().notifications.values() if str(missing.id) in (n.body or "")]
    if design == "legacy":
        assert not reviews and not alerts
        return
    assert len(reviews) == 2
    assert all(any(key in r["reason"] for r in reviews) for key in ("겨울축제", "봄축제"))
    alert, = alerts
    assert alert.kind == "needs_info" and alert.recipient_id == seed.TEACHER


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_upload_sections_and_missing_date_notification(client, director, teacher, teacher_other, monkeypatch, design):
    from tests.integration.api.helpers import BASE
    from tests.integration.api.test_resources import upload

    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    monkeypatch.setattr(store, "now", lambda: datetime(2026, 12, 17, 13, tzinfo=KST))
    text = "## 전시\n- 12/23(수) 13:15 개막합니다.\n## 발표회\n- 미정입니다.\n## 운동회\n- 준비 중입니다."
    options = {"classroom_ids[]": str(seed.CLASS_STAR)}
    for status in (202, 200):
        response = upload(client, director, "[TEST] 전시.txt", text.encode(), **options)
        assert response.status_code == status
        doc = response.json()["document"]
        assert doc["status"] == "active" and doc["ingest_status"] == "succeeded"
        assert doc["chunk_count"] == (3 if design == "a" else 1)
    for headers, count in ((teacher, int(design == "a")), (teacher_other, 0)):
        items = client.get(BASE + "/notifications", headers=headers).json()["items"]
        alerts = [n for n in items if doc["id"] in (n["body"] or "")]
        assert len(alerts) == count
        assert all(n["kind"] == "needs_info" and "미정" not in n["body"] for n in alerts)
    reviews = [r for r in store.state().agent_reviews.values() if r["source_id"] == doc["id"]]
    if design == "legacy":
        assert not reviews
        return
    assert len(reviews) == 3
    assert sum("H3" in r["holds"] for r in reviews) == 2
    good, = [r for r in reviews if not r["holds"]]
    assert good["payload"]["event_key"] == "전시" and good["payload"]["evidence_ids"]
