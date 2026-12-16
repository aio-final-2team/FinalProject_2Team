"""[TEST] A 상담·회신과 행사 점검의 실제 저장 경로를 확인한다."""

from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_a_decisions import decide, prepare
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


def test_dismiss_keeps_other_reply_actionable(db_client, seeded_db):
    rid, (first, second), _ = prepare(seeded_db, count=2)
    dismissed = decide(db_client, first, "dismiss", reason_code="wrong_fact")
    assert dismissed.status_code == 200, dismissed.text
    approved = decide(db_client, second)
    assert approved.status_code == 200, approved.text
    assert dismissed.json()["request"]["status"] == "awaiting_review"
    assert approved.json()["request"]["status"] == "sent_or_booked"
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT closed_at FROM requests WHERE id=:id"), dict(id=rid)) is None
        assert conn.scalars(text("SELECT body FROM request_messages WHERE request_id=:id ORDER BY id"),
                            dict(id=rid)).all() == ["[TEST] 문의", "[TEST] 답 1"]


def test_parent_action_matches_consultation_card(db_client, seeded_db):
    question, (cid,), _ = prepare(seeded_db, "consultation", question=True)
    proposal, _, _ = prepare(seeded_db, "consultation")
    assert decide(db_client, cid).json()["request"]["status"] == "needs_info"
    parent = auth(seed.PARENT)
    assert db_client.get(f"{BASE}/requests/{question}", headers=parent).json()["consultation"]["slots"] == []
    listing = db_client.get(f"{BASE}/requests?status=needs_info", headers=parent).json()
    actions = {row["id"]: row["next_action"] for row in listing["items"]}
    assert actions[str(proposal)] == "시간을 골라 주세요"
    assert actions[str(question)] == "정보를 더 알려 주세요"
