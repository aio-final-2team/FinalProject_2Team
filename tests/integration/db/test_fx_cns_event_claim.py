"""[TEST] 닫힌 분류를 다시 열지 않고 원장만 충돌 항목을 단독 재대조한다."""

import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.consultations import event_checks
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Claim
from tests.integration.db.test_a_schedule import document
from tests.integration.db.test_a_sources import EVENT, ORG, upload


def test_only_director_can_lock_held_check(seeded_db):
    old, _ = upload(f"{EVENT} 2026-12-23(금)")
    with seeded_db.begin() as conn:
        _, _, pending = document(conn, old)
    new, _ = upload(f"{EVENT} 2026-12-23(수)", old=old["id"])
    with seeded_db.begin() as conn:
        event, _, ref = document(conn, new)
        assert ref == pending
        root = store.enqueue(conn, ORG, event)
    with seeded_db.begin() as conn:
        with pytest.raises(ValueError):
            event_checks.event_inputs(conn, event, None, EVENT)
        with pytest.raises(PermissionError):
            event_checks.event_inputs(conn, event, None, EVENT, confirmed_by=seed.TEACHER)
        with pytest.raises(ValueError):
            event_checks.event_inputs(conn, event, Claim(root, 1), EVENT, confirmed_by=seed.DIRECTOR)
        assert conn.scalar(text("SELECT resolved_at FROM event_checks WHERE id=:id"), dict(id=pending)) is None
        data = event_checks.event_inputs(conn, event, None, EVENT, confirmed_by=seed.DIRECTOR)
        assert data["facts"] and not data["conflicts"] and not data["correction_pending"]
        with seeded_db.begin() as other:
            assert other.scalar(text("""
                SELECT id FROM agent_dispatch WHERE incident_id=:incident AND status='held' FOR UPDATE SKIP LOCKED
            """), dict(incident=event.incident_id)) is None
        current = store.get_dispatch(conn, ORG, root)
        assert (current["status"], current["attempt"], current["lease_until"]) == ("done", 1, None)
