"""[TEST] 모의 자료 교체와 교직원 알림 노출을 실제 HTTP로 확인해요."""

from dataclasses import replace
from datetime import datetime

import pytest

from app.core import config
from app.core.schedule import KST
from app.mock import seed, store
from tests.integration.api.helpers import BASE


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_replacement_moves_calendar_and_staff_reminders(client, teacher, parent, teacher_other, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))

    def upload(day, **data):
        response = client.post(BASE + "/documents", headers=teacher,
                               data=dict(doc_type="notice", visibility="all", effective_from="2032-12-01",
                                         classroom_ids=str(seed.CLASS_STAR), **data),
                               files={"file": ("[TEST] 일정.txt", f"- 숲소풍: {day} 준비물 물병".encode())})
        assert response.status_code == 202, response.text
        return response.json()["document"]

    def visible(actor):
        result = client.get(BASE + "/notifications", headers=actor)
        assert result.status_code == 200, result.text
        return [n for n in result.json()["items"] if "숲소풍" in (n["body"] or "")]

    def confirm(document, day, **more):
        response = client.post(BASE + "/calendar/events", headers=teacher, json=dict(
            document_id=document["id"], title="숲소풍", date=day, **more))
        assert response.status_code == 201, response.text
        return response.json()

    first = upload("2032-12-17")
    event = confirm(first, "2032-12-17")
    second = upload("2032-12-20", replaces_document_id=first["id"])
    assert second == {
        "id": second["id"], "title": "[TEST] 일정.txt", "display_title": "[TEST] 일정", "doc_type": "notice", "visibility": "all",
        "classroom_ids": [str(seed.CLASS_STAR)], "effective_from": "2032-12-01", "effective_to": None,
        "status": "active", "ingest_status": "succeeded", "supersedes_id": first["id"], "chunk_count": 1,
        "conflicts": [], "error": None, "menu_review": None, "event_review": None, "reading_review": None,
        "comparison": None, "checking": [], "open_conflicts": 0, "withdraw": None,
    }
    old = client.get(f"{BASE}/documents/{first['id']}", headers=teacher)
    assert old.json()["document"]["status"] == "superseded"
    # 새 판을 올려도 확인한 날은 그대로고, 선생님이 바뀐 날을 확인하면 달력과 알림이 같이 옮겨 가요.
    before = {"event_id": event["event_id"], "date": "2032-12-17", "end_date": None, "closed": False}
    period = {"from": "2032-12-17", "to": "2032-12-20"}
    calendar = lambda: [(r["date"], r["document_id"]) for r in client.get(BASE + "/calendar", headers=teacher, params=period).json()["items"]]  # noqa: E731
    assert calendar() == [("2032-12-17", second["id"])]
    confirm(second, "2032-12-20", replaces=before)
    assert calendar() == [("2032-12-20", second["id"])]
    if design == "legacy":
        assert sum(n.dedupe_key.startswith("calendar:") for n in store.state().notifications.values()) == 0
        monkeypatch.setattr(store, "now", lambda: datetime(2032, 12, 20, 10, tzinfo=KST))
        assert not visible(teacher)
        return
    monkeypatch.setattr(store, "now", lambda: datetime(2032, 12, 16, 17, tzinfo=KST))
    assert not visible(teacher)
    monkeypatch.setattr(store, "now", lambda: datetime(2032, 12, 17, 17, tzinfo=KST))
    assert len(visible(teacher)) == 2
    monkeypatch.setattr(store, "now", lambda: datetime(2032, 12, 20, 10, tzinfo=KST))
    rows = visible(teacher)
    assert len(rows) == 3 and all("2032-12-20" in n["body"] for n in rows)
    assert {n["kind"] for n in rows} == {"needs_info"}
    assert not visible(teacher_other) and not visible(parent)
    store.state().classroom_staff.clear()
    assert not visible(teacher)
    assert client.post(f"{BASE}/notifications/{rows[0]['id']}/read", headers=teacher).status_code == 404

