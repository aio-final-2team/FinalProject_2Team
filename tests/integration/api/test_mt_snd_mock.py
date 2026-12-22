"""[TEST] 모의 발송도 보호자 목록을 열 때 한 번만 성공 이력을 남겨요."""

from dataclasses import replace

from app.core import config
from app.mock import seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_daily_notes import sent_child_note


def test_teacher_retries_failed_recipient_once(client, teacher, teacher_other, parent, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    note = sent_child_note(client, teacher)
    path = f"{BASE}/daily-notes/drafts/{note['input_id']}/delivery"
    notices = store.state().notifications
    target, = [n for n in notices.values() if n.kind == "note_sent" and n.recipient_id == seed.PARENT]
    target.status = "failed"
    target.body = "[TEST] 모의 알림 원문"
    keys = set(notices)
    assert client.get(path, headers=teacher).json()["failed_count"] == 1
    assert client.post(path + "/retry", headers=parent).status_code == 403
    assert client.post(path + "/retry", headers=teacher_other).status_code == 404
    assert target.status == "failed"
    for count in (1, 0):
        assert client.post(path + "/retry", headers=teacher).json()["requeued_count"] == count
        assert client.get(BASE + "/notifications", headers=parent).status_code == 200
    assert set(notices) == keys and target.status == "sent"
    assert client.get(path, headers=teacher).json()["failed_count"] == 0
    data = [e.detail for e in store.state().events if e.detail.get("tool") == "guardian_delivery"
            and e.detail["target_id"] == target.id]
    assert [d["outcome"] for d in data] == ["requeued", "sent"]
    assert target.body not in str(data)
