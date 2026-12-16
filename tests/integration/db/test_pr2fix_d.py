"""[TEST] 답변 근거와 돌봄 처리의 legacy·A 경계를 검증해요."""

from sqlalchemy import text

from app.mock import seed
from app.modules.requests import care_read
from tests.integration.db.test_cards import auth
from tests.integration.db.test_care_read import BASE, submit


def test_legacy_extra_message_keeps_extracted_relation(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] 할머니가 데리러 가요.")

    class Reader:
        def json(self, system, user):
            response = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                                      json={"body": "[TEST] 조금 늦을게요."})
            assert response.status_code == 201
            return {"pickup_relation": "할머니"}

    assert care_read.read_care(rid, Reader())
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT care_detail->>'pickup_relation' FROM requests WHERE id=:id"),
                           {"id": rid}) == "할머니"
