"""[TEST] 확인 뒤에는 후속 요청을 만들 수 없다는 기존 흐름을 실제 DB로 확인해요."""
from tests.integration.api.test_a_review_api import URL, prepare, request_source
from tests.integration.db.test_cards import auth
from app.mock import seed


def test_confirm_removes_review_and_disallows_followup(db_client, seeded_db):
    source = request_source("db")
    review = prepare("consultation", "consult_slots", source=source)
    headers = auth(seed.TEACHER)
    item, = db_client.get(URL, headers=headers).json()["items"]
    assert "create_followup" in item["allowed_actions"]
    path = f"{URL}/{review}/decisions"
    confirmed = db_client.post(path, headers=headers, json=dict(version=1, action="confirm"))
    assert confirmed.status_code == 200, confirmed.text
    assert db_client.get(URL, headers=headers).json()["total"] == 0
    followup = db_client.post(path, headers=headers, json=dict(version=2, action="create_followup"))
    assert followup.status_code == 409 and followup.json()["error"]["code"] == "INVALID_TRANSITION"
