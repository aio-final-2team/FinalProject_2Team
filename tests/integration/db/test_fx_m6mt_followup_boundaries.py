"""[TEST] 부가 문의·상담은 사람 결정으로 원래 보호자·아이에 한 번만 연결한다."""

from uuid import UUID

import pytest
from sqlalchemy import text

from app.api.schemas.agent_reviews import ReviewDecision
from app.core import users
from app.mock import seed
from app.modules.orchestration import review_actions
from app.modules.requests import commands
from tests.integration.db import test_fx_m6mt_requests as mixed

scenario = mixed.scenario


@pytest.mark.parametrize("primary", ["complaint", "pickup", "medication"])
@pytest.mark.parametrize("secondary,quote", [mixed.X15[1], mixed.X14[1]], ids=["inquiry", "consultation"])
def test_human_followup_preserves_scope_quote_and_primary(seeded_db, scenario, primary, secondary, quote):
    create, _, _, _ = scenario
    primary_quote = {"complaint": mixed.X14[0][1], "pickup": mixed.X15[0][1],
                     "medication": "[TEST] 오늘 투약도 부탁드려요."}[primary]
    rid = create([(primary, primary_quote), (secondary, quote)])
    teacher = users.get_user(seed.TEACHER)
    rows = review_actions.listing(teacher, None, None, 1, 100)["items"]
    row, = [r for r in rows if r["target"]["source_id"] == str(rid)
            and r["target"]["work_type"] == secondary]
    assert "create_followup" in row["allowed_actions"]
    with seeded_db.connect() as conn:
        original = commands.get_request(conn, seed.ORG, rid)
        assert not conn.scalar(text("SELECT id FROM requests WHERE client_request_id LIKE 'followup:%'"))
    decision = ReviewDecision(action="create_followup", version=row["version"])
    result = review_actions.decide(teacher, row["id"], decision)
    assert review_actions.decide(teacher, row["id"], decision) == result.model_dump(mode="json")
    linked = UUID(str(result.followup_request_id))
    with seeded_db.begin() as conn:
        dispatch_id = conn.scalar(text("""
            SELECT id FROM agent_dispatch WHERE incident_id=:id AND work_type=:work
        """), dict(id=rid, work=secondary))
        assert commands.create_followup(conn, seed.ORG, dispatch_id, teacher.id) == linked
        req = commands.get_request(conn, seed.ORG, linked)
        assert (req["type"], req["body"], req["requester_id"], req["child_id"], req["classroom_id"]) == (
            secondary, quote, seed.PARENT, seed.CHILD, seed.CLASS_STAR)
        assert req["previous_request_id"] is None
        assert len(commands.messages(conn, seed.ORG, linked)) == 1
        assert conn.scalar(text("SELECT count(*) FROM requests WHERE client_request_id LIKE 'followup:%'")) == 1
        assert commands.get_request(conn, seed.ORG, rid) == original
        assert not conn.scalar(text("SELECT 1 FROM consultation_bookings WHERE request_id=:id"), dict(id=linked))
