"""[TEST] 모의 검토함도 교직원 원문 없는 사건을 재점검하지 않는다."""

from copy import deepcopy
from dataclasses import replace

import pytest

from app.core import config
from app.mock import seed, store
from tests.integration.api.helpers import BASE


@pytest.mark.parametrize(("body", "reviewer"), [
    ("[TEST] 준비물을 알려 주세요", "teacher"),
    ("[TEST] 아이가 다쳤어요", "director"),
])
def test_mock_instruction_recheck_after_switch_off(client, teacher, request, monkeypatch, body, reviewer):
    actor = request.getfixturevalue(reviewer)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    data = dict(classroom_id=str(seed.CLASS_STAR), body=body)
    posted = client.post(BASE + "/staff/instructions", headers=teacher, json=data)
    assert posted.status_code == 200, posted.text
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert client.post(BASE + "/staff/instructions", headers=teacher, json=data).status_code == 404
    item, = [r for r in client.get(BASE + "/staff/reviews", headers=actor).json()["items"]
             if r["target"]["source_id"] == posted.json()["source_id"]]
    assert item["allowed_actions"] == ["confirm"]
    before = deepcopy(store.state().agent_reviews)
    decision = f"{BASE}/staff/reviews/{item['id']}/decisions"
    result = client.post(decision, headers=actor, json=dict(action="recheck", version=item["version"]))
    assert result.status_code == 409 and result.json()["error"]["code"] == "INVALID_TRANSITION"
    assert store.state().agent_reviews == before
    assert client.post(decision, headers=actor, json=dict(action="confirm", version=item["version"])).status_code == 200
