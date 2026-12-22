"""[TEST] mock도 돌봄 버튼 뒤의 문의·상담을 유지하고 사람이 별도로 연결한다."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from app.core import config
from app.mock import seed, store
from tests.integration.api.helpers import BASE


@pytest.mark.parametrize("action", ["confirm", "complete"])
def test_mock_care_progress_keeps_secondary_followup(client, parent, teacher, monkeypatch, action):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    parts = [("pickup", "[TEST] 제가 오늘 직접 귀가를 도와요."),
             ("inquiry", "신청서 마감은 언제예요?"), ("consultation", "내일 면담도 신청합니다.")]
    monkeypatch.setattr(store, "_mock_proposal", lambda _: dict(
        items=[dict(work_type=job, quote=quote) for job, quote in parts]))
    incoming = client.post(BASE + "/requests", headers=parent, json=dict(
        client_request_id=str(uuid4()), type="pickup", body=" ".join(quote for _, quote in parts),
        child_id=str(seed.CHILD), pickup_guardian_id=str(seed.PARENT)))
    assert incoming.status_code == 202, incoming.text
    rid = incoming.json()["request"]["id"]
    for decision in (["confirm"] if action == "confirm" else ["confirm", "complete"]):
        response = client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                               json=dict(decision=decision, version=1, pickup_guardian_id=str(seed.PARENT)))
        assert response.status_code == 200, response.text
    url = BASE + "/staff/reviews"
    rows = [r for r in client.get(url, headers=teacher).json()["items"] if r["target"]["source_id"] == rid]
    assert {r["target"]["work_type"] for r in rows} == {"inquiry", "consultation"}
    consultation, = [r for r in rows if r["target"]["work_type"] == "consultation"]
    linked = client.post(f"{url}/{consultation['id']}/decisions", headers=teacher,
                         json=dict(action="create_followup", version=consultation["version"]))
    assert linked.status_code == 200, linked.text
    req = store.get_request(UUID(linked.json()["followup_request_id"]))
    assert (req.type, req.body, req.child_id, req.requester_id) == (
        "consultation", parts[-1][1], seed.CHILD, seed.PARENT)
    assert not store.confirmed_booking_of(req.id)
