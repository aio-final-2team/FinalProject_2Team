"""[TEST] 모의 자료 교체와 교직원 알림 노출을 실제 HTTP로 확인해요."""

from datetime import datetime

from app.core.schedule import KST
from app.mock import seed, store
from tests.integration.api.helpers import BASE


def test_replacement_moves_calendar_and_staff_reminders(client, teacher, parent, teacher_other, monkeypatch):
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

    first = upload("2032-12-17")
    second = upload("2032-12-20", replaces_document_id=first["id"])
    assert second["supersedes_id"] == first["id"]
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


def test_mock_policy_change_does_not_refresh_calendar(client, teacher, monkeypatch):
    from app.mock import calendar

    calls = []
    monkeypatch.setattr(calendar, "sync_reminders", lambda *args: calls.append(True))
    data = dict(doc_type="policy", visibility="all", effective_from="2032-12-01")
    for day in ("2032-12-17", "2032-12-20"):
        response = client.post(BASE + "/documents", headers=teacher, data=data,
                               files={"file": ("[TEST] 규정.txt", f"- 시행 기준: {day}".encode())})
        assert response.status_code == 202, response.text
        data["replaces_document_id"] = response.json()["document"]["id"]
    assert not calls
