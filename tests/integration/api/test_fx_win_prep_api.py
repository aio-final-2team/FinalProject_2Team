"""[TEST] 모의 창구도 담임만 준비 메모를 열 수 있다."""

from dataclasses import replace
from uuid import uuid4

from app.core import config
from app.mock import seed, store
from app.mock.records import Note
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
    day = store.now().date()
    line = dict(key="child", label="아이 메모", value="[TEST] 줄을 한 번 넘었어요 010-1234-5678")
    for status, items in (("sent", [dict(key="day", label="오늘 하루", value="[TEST] 반 활동"), line]), ("ready", [line])):
        note = Note(uuid4(), seed.ORG, uuid4(), seed.CHILD, day, dict(items=items), status, [])
        store.state().notes[note.id] = note
    memo = client.get(path, headers=teacher).json()
    # 모의 서버는 AI를 부르지 않아 보낸 알림장의 아이 이야기만 줘요.
    assert memo["changes"] is None and memo["notes"] == [dict(date=str(day), text="[TEST] 줄을 한 번 넘었어요 [전화번호]")]
    assert client.get(path, headers=director).status_code == 403
    assert client.get(path, headers=teacher_other).status_code == 404
    reviews = [r for r in store.state().agent_reviews.values() if r["source_id"] == key]
    assert len(reviews) == 1 and reviews[0]["purpose"] == "consult_prep"
    assert not any(client.get(BASE + "/staff/reviews", headers=director).json()["items"])
