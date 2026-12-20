"""[TEST] 실제 분류 선점이 닫힌 뒤 행사 점검 보고로 정정을 배정한다."""

from datetime import date
from unittest.mock import Mock
from uuid import uuid4

from sqlalchemy import text

from agents.graphs.dispatch import dispatch
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, Incident, OwnerPorts, RoleResult, Scope


def test_event_check_assigns_correction(seeded_db):
    scope = Scope(seed.ORG, seed.CLASS_STAR, seed.DIRECTOR, date.today())
    event = Incident(seed.ORG, uuid4(), "document", uuid4(), 1, None, scope, "[TEST]")
    with seeded_db.begin() as conn:
        until = conn.scalar(text("SELECT clock_timestamp() + interval '3 minutes'"))
        root = store.enqueue(conn, seed.ORG, event)
        claim = store.claim(conn, seed.ORG, root, until)
        assert claim is not None

    ports = OwnerPorts(transaction=seeded_db.begin, store=store, cards=cards, **{
        k: Mock() for k in OwnerPorts.__annotations__ if k not in ("transaction", "store", "cards", "final_check")})
    worker = Mock()
    worker.json.return_value = {"tool": "event_check"}
    draft = CardDraft("reply_draft", "correction", {"text": "[TEST]"})
    ports.reply.draft_answer.side_effect = lambda e, item, sources: RoleResult(item, (draft,))
    check, correction = dispatch(event, ports, claim, lease_until=until, triggers=("event_check",),
                                 workers={"schedule": worker},
                                 inputs={"event_key": "[TEST]", "facts": [], "conflicts": [{"id": 1}]})
    assert check.reports[0].needed == "correction" and correction.cards == (draft,)
    with seeded_db.connect() as conn:
        rows = conn.execute(text("""
            SELECT id, seq, work_type, status, attempt, lease_until FROM agent_dispatch
            WHERE org_id=:org AND incident_id=:incident ORDER BY seq NULLS FIRST
        """), dict(org=seed.ORG, incident=event.incident_id)).all()
        assert [(r.seq, r.work_type, r.status) for r in rows] == [
            (None, None, "done"), (1, "event_check", "held"), (2, "correction", "done")]
        assert all(r.attempt == 1 and r.lease_until is None for r in rows)
        assert conn.scalars(text("SELECT code FROM agent_holds WHERE dispatch_id=:id"),
                            {"id": rows[1].id}).all() == ["H1"]
        review, = cards.reviews(conn, seed.ORG, rows[1].id)
        assert (review["kind"], review["purpose"]) == ("director_report", "event_check")
        assert review["payload"]["summary"] == check.holds[0].reason
