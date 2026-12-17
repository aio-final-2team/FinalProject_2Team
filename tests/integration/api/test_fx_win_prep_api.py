"""[TEST] 모의 창구도 담임만 준비 메모를 열 수 있다."""

from dataclasses import replace
from uuid import uuid4

from app.core import config
from app.mock import seed, store
from tests.integration.api.helpers import BASE


def test_mock_private_preparation(client, teacher, teacher_other, director, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    url = BASE + "/staff/instructions"
    data = dict(classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD), work_type="consult_prep",
                client_request_id=str(uuid4()), body="[TEST] 오늘 관찰로 상담을 준비해 주세요")
    response = client.post(url, json=data, headers=teacher)
    assert response.status_code == 200, response.text
    assert client.post(url, json=data, headers=teacher).json() == response.json()
    assert client.post(url, json=data, headers=director).status_code == 403
    key = response.json()["source_id"]
    path = f"{url}/{key}/preparation"
    assert client.get(path, headers=teacher).json()["observations"] == []
    assert client.get(path, headers=director).status_code == 403
    assert client.get(path, headers=teacher_other).status_code == 404
    reviews = [r for r in store.state().agent_reviews.values() if r["source_id"] == key]
    assert len(reviews) == 1 and reviews[0]["purpose"] == "consult_prep"
    assert not any(client.get(BASE + "/staff/reviews", headers=director).json()["items"])
