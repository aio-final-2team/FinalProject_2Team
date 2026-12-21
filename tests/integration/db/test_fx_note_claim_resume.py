"""[TEST] 장애 뒤 항목만 재개할 때도 실행자 선점을 전달해야 해요."""

from app.core.pii_fields import pii_json

from app.mock import seed
from app.modules.orchestration import entry, store
from tests.integration.db.test_care_read import agent as agent
from tests.integration.db.test_fx_note_claim_guard import claimed_care


def test_recovered_care_item_keeps_automatic_quote_filling(db_client, seeded_db, agent):
    event, _, claim = claimed_care(db_client, seeded_db, "pickup")
    agent.answer = {"pickup_relation": "할머니"}
    with seeded_db.begin() as conn:
        row = store.get_dispatch(conn, seed.ORG, claim.dispatch_id)
        assert store.recover_expired(conn, seed.ORG, row["lease_until"]) == [claim.dispatch_id]
    entry.run_dispatch(claim.dispatch_id)
    with seeded_db.connect() as conn:
        relation = conn.scalar(pii_json("SELECT care_detail FROM requests WHERE id=:id", reads=("requests.care_detail",)),
                               dict(id=event.source_id)).get("pickup_relation")
        work = store.get_dispatch(conn, seed.ORG, claim.dispatch_id)
    assert relation == "할머니", "[TEST] 재선점한 정상 돌봄 실행에 서버 Claim이 전달되지 않았어요"
    assert work["status"] == "done" and work["attempt"] == 2 and agent.calls == 1
