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


def test_mock_free_text_and_human_review(monkeypatch, client, teacher, director):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    for body, actor, kind in [("[TEST] 문의해요", teacher, "reply_draft"),
                              ("[TEST] 아이가 다쳤어요", director, "director_report")]:
        data = dict(classroom_id=str(seed.CLASS_STAR), body=body)
        posted = client.post(URL, json=data, headers=teacher)
        assert posted.status_code == 200
        items = client.get(BASE + "/staff/reviews", headers=actor).json()["items"]
        assert [r["kind"] for r in items if r["target"]["source_id"] == posted.json()["source_id"]] == [kind]
    assert client.post(URL, json=data | dict(work_type="pickup"), headers=teacher).status_code == 422


def test_openapi_for_started_design(client):
    spec = client.get("/openapi.json").json()
    enabled = config.settings.agent_design == "a"
    assert (URL in spec["paths"]) == enabled
    schemas = spec["components"]["schemas"]
    assert ("StaffInstruction" in schemas) == ("StaffReceipt" in schemas) == enabled
    if enabled:
        assert set(schemas["StaffInstruction"]["required"]) == {"classroom_id", "body"}
        assert schemas["StaffReceipt"]["required"] == ["source_id"]
