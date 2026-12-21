"""[TEST] 돌봄 저장은 실행자가 가진 선점의 ID·번호·만료를 확인해요."""

from dataclasses import replace
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import care_service, ports
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Claim, Incident, Scope, WorkItem
from tests.integration.db.test_a_dispatch_store import assign, deadline
from tests.integration.db.test_care_read import agent as agent, submit


def claimed_care(client, engine, kind):
    body = "[TEST] 시럽 2.5ml" if kind == "medication" else "[TEST] 할머니가 데리러 가요."
    rid = UUID(submit(client, kind, body))
    target = Scope(seed.ORG, seed.CLASS_STAR, seed.PARENT, datetime.now(KST).date(),
                   seed.TEACHER, seed.CHILD, seed.PARENT)
    with engine.begin() as conn:
        version = conn.scalar(text("SELECT max(id) FROM request_messages WHERE request_id=:id"), dict(id=rid))
        event = Incident(seed.ORG, rid, "request", rid, version, kind, target, "[TEST]")
        item = WorkItem(1, kind)
        key, = assign(conn, event, item)
        claim = store.claim(conn, seed.ORG, key, deadline(conn))
    return event, item, claim


@pytest.mark.parametrize("kind", ["medication", "pickup"])
@pytest.mark.parametrize("reclaimed", [False, True])
def test_current_attempt_can_fill_empty_fields(db_client, seeded_db, agent, kind, reclaimed):
    event, item, claim = claimed_care(db_client, seeded_db, kind)
    if reclaimed:
        with seeded_db.begin() as conn:
            old = store.get_dispatch(conn, seed.ORG, claim.dispatch_id)
            assert store.recover_expired(conn, seed.ORG, old["lease_until"]) == [claim.dispatch_id]
            claim = store.claim(conn, seed.ORG, claim.dispatch_id, deadline(conn))
            assert claim.attempt == 2
    field, value = ("medication_dose", "2.5ml") if kind == "medication" else ("pickup_relation", "할머니")
    agent.answer = {field: value}
    with seeded_db.begin() as conn:
        result = ports.review_care(conn, seed.ORG, event, replace(item, claim=claim))
        assert result.needs_info and not result.cards
    with seeded_db.connect() as conn:
        req = conn.execute(pii_json("SELECT status,care_detail FROM requests WHERE id=:id", reads=('requests.care_detail',)),
                           dict(id=event.source_id)).mappings().one()
        assert req["status"] == "received" and req["care_detail"][field] == value
        assert req["care_detail"]["ai_read_fields"] == [field]


@pytest.mark.parametrize("invalid", ["missing", "wrong_id", "wrong_attempt", "expired"])
def test_invalid_claim_never_changes_care(db_client, seeded_db, agent, invalid):
    event, item, claim = claimed_care(db_client, seeded_db, "pickup")
    agent.answer = {"pickup_relation": "할머니"}
    if invalid == "missing":
        claim = None
    elif invalid == "wrong_id":
        claim = Claim(uuid4(), claim.attempt)
    elif invalid == "wrong_attempt":
        claim = replace(claim, attempt=claim.attempt + 1)
    else:
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE agent_dispatch SET lease_until=clock_timestamp()-interval '1s' WHERE id=:id"),
                         dict(id=claim.dispatch_id))
    with seeded_db.begin() as conn:
        if invalid == "missing":
            with pytest.raises(ValueError, match="실행자의 돌봄 선점"):
                ports.review_care(conn, seed.ORG, event, item)
        else:
            assert isinstance(ports.review_care(conn, seed.ORG, event, replace(item, claim=claim)),
                              care_service.SupersededCare)
    with seeded_db.connect() as conn:
        assert not conn.scalar(pii_json("SELECT care_detail FROM requests WHERE id=:id", reads=("requests.care_detail",)),
                               dict(id=event.source_id)).get("pickup_relation")


def test_claim_replaced_during_model_call_cannot_write(db_client, seeded_db, agent, monkeypatch):
    event, item, claim = claimed_care(db_client, seeded_db, "pickup")

    def reclaim(*args):
        with seeded_db.begin() as conn:
            old = store.get_dispatch(conn, seed.ORG, claim.dispatch_id)
            store.recover_expired(conn, seed.ORG, old["lease_until"])
            assert store.claim(conn, seed.ORG, claim.dispatch_id, deadline(conn)).attempt == 2
        return {"pickup_relation": "할머니"}

    monkeypatch.setattr(agent, "json", reclaim)
    with seeded_db.begin() as conn:
        assert isinstance(ports.review_care(conn, seed.ORG, event, replace(item, claim=claim)),
                          care_service.SupersededCare)
    with seeded_db.connect() as conn:
        assert not conn.scalar(pii_json("SELECT care_detail FROM requests WHERE id=:id", reads=("requests.care_detail",)),
                               dict(id=event.source_id)).get("pickup_relation")
