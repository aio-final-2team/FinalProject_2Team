"""[TEST] 원문을 보관하지 않는 교직원 지시는 재점검으로 다시 열지 않는다."""

import pytest
from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_fx_win_staff import inquiry as inquiry


@pytest.mark.parametrize("state", ["pending", "confirmed", "unassigned"])
def test_staff_instruction_recheck_is_rejected(inquiry, db_client, seeded_db, state):
    response = db_client.post(BASE + "/staff/instructions", headers=auth(seed.TEACHER),
                              json=inquiry | dict(body="[TEST] 없는 자료를 알려 주세요"))
    assert response.status_code == 200, response.text
    source = response.json()["source_id"]
    actor = seed.DIRECTOR if state == "unassigned" else seed.TEACHER
    url = BASE + "/staff/reviews"

    def current():
        response = db_client.get(url, headers=auth(actor))
        assert response.status_code == 200, response.text
        return next(r for r in response.json()["items"] if r["target"]["source_id"] == source)

    def snapshot():
        with seeded_db.connect() as conn:
            return (
                conn.execute(text("SELECT * FROM agent_dispatch WHERE source_id=:source ORDER BY id"),
                             dict(source=source)).all(),
                conn.execute(text("SELECT * FROM agent_holds ORDER BY id")).all(),
                conn.execute(text("SELECT * FROM events ORDER BY id")).all(),
                tuple(conn.scalar(text(f"SELECT count(*) FROM {table}"))
                      for table in ("cards", "approvals", "notifications", "consultation_bookings")),
            )

    item = current()
    decision = f"{url}/{item['id']}/decisions"
    if state == "confirmed":
        confirmed = db_client.post(decision, headers=auth(actor),
                                   json=dict(version=item["version"], action="confirm"))
        assert confirmed.status_code == 200, confirmed.text
    elif state == "unassigned":
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE agent_reviews SET status='unassigned',assignee_id=NULL WHERE id=:id"),
                         dict(id=item["id"]))
    item = current()
    before = snapshot()
    result = db_client.post(decision, headers=auth(actor),
                            json=dict(version=item["version"], action="recheck"))
    assert result.status_code == 409, result.text
    assert result.json()["error"]["code"] == "INVALID_TRANSITION"
    assert item["allowed_actions"] == (["confirm"] if state == "pending" else [])
    assert snapshot() == before
