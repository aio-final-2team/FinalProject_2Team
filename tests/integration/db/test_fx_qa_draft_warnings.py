"""[TEST] 근거·검사 경고는 답장 카드에만 붙여요. 글이 빈 답장 카드에도 붙여요."""
import json

import pytest
from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_a_decisions import prepare
from tests.integration.db.test_cards import BASE, auth


@pytest.mark.parametrize("kind,draft_text,expected", [
    ("consult_slots", "", False), ("reply_draft", "", True), ("reply_draft", "[TEST] 답변", True)])
def test_reply_warnings_only_on_reply_cards(db_client, seeded_db, kind, draft_text, expected):
    _, (cid,), _ = prepare(seeded_db, "consultation" if kind == "consult_slots" else "inquiry")
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET draft=CAST(:draft AS jsonb),check_result=NULL WHERE id=:id"),
                     dict(id=cid, draft=json.dumps({"text": draft_text, "no_evidence": True})))
    response = db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER))
    assert response.status_code == 200, response.text
    warnings = response.json()["warnings"]
    assert ("no_evidence" in warnings) == expected
    assert ("check_unavailable" in warnings) == expected
