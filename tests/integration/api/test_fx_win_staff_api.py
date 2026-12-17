"""[TEST] 모의 창구도 교직원 권한과 기존 검토함을 쓴다."""

from dataclasses import replace
from uuid import uuid4

from app.core import config
from app.mock import seed, store
from tests.integration.api.helpers import BASE

URL = BASE + "/staff/instructions"


def test_mock_staff_review(monkeypatch, client, teacher, teacher_other, parent, director):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    data = dict(classroom_id=str(seed.CLASS_STAR), client_request_id=str(uuid4()), body="[TEST] 당번은?", work_type="inquiry")
    state = store.state()
    before = len(state.requests), len(state.cards)
    assert client.post(URL, json=data, headers=parent).status_code == 403
    assert client.post(URL, json=data, headers=teacher_other).status_code == 404
    assert client.post(URL, json=data | dict(child_id=str(seed.CHILD_OTHER)), headers=director).status_code == 404
    response = client.post(URL, json=data, headers=teacher)
    assert response.status_code == 200
    assert client.post(URL, json=data, headers=teacher).json() == response.json()
    items = client.get(BASE + "/staff/reviews", headers=teacher).json()["items"]
    item, = [r for r in items if r["target"]["source_id"] == response.json()["source_id"]]
    assert item["kind"] == "reply_draft" and not item["target"]["card_id"]
    assert (len(state.requests), len(state.cards)) == before
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert client.post(URL, json=data, headers=director).status_code == 404
