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


@pytest.mark.parametrize("draft_text,expected", [("[TEST] 다른 가능한 날짜를 알려 주세요.", []), ("", ["no_evidence", "check_unavailable"])])
def test_consultation_question_has_no_reply_warnings(db_client, seeded_db, draft_text, expected):
    """날짜를 되묻는 정해진 글에는 붙이지 않고, 담임이 직접 써야 하는 빈 카드에는 남긴다."""
    _, (cid,), _ = prepare(seeded_db, "consultation", question=True)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET draft=CAST(:draft AS jsonb) WHERE id=:id"), dict(id=cid, draft=json.dumps({"text": draft_text})))
    assert db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER)).json()["warnings"] == expected
