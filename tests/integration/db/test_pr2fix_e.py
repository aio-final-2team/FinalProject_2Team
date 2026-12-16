"""[TEST] A 상담·회신과 행사 점검의 실제 저장 경로를 확인한다."""

from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_a_decisions import prepare
from tests.integration.db.test_cards import BASE, auth


def test_booking_enqueues_preparation_once(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, "consultation")
    with seeded_db.connect() as conn:
        slot = conn.scalar(text("SELECT min(id) FROM consultation_slots WHERE card_id=:id"), dict(id=cid))
    choice = db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json={"slot_ids": [slot]})
    assert choice.status_code == 200
    url = f"{BASE}/cards/{cid}/bookings"
    data = dict(version=1, slot_id=slot)
    response = db_client.post(url, headers=auth(seed.TEACHER), json=data)
    assert response.status_code == 200, response.text
    assert db_client.post(url, headers=auth(seed.TEACHER), json=data).status_code == 409
    with seeded_db.connect() as conn:
        assert conn.scalar(text("""
            SELECT count(*) FROM agent_dispatch WHERE org_id=:org AND source_id=:id AND source_kind='consult_prep'
        """), dict(org=seed.ORG, id=response.json()["booking"]["id"])) == 1
