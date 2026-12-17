"""[TEST] 상담·알림 이력 이름과 행사 해결자 칸을 함께 올리고 내린다."""

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.mock import seed

ACTIONS = ("consultation_note_uploaded", "consultation_note_edited", "consultation_note_confirmed",
           "notification_deferred")


def test_actions_and_resolver_round_trip(seeded_db, alembic_config):
    def columns(table="event_checks"):
        return {c["name"] for c in inspect(seeded_db).get_columns(table)}

    def insert(conn, action):
        return conn.scalar(text("""
            INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system',:action) RETURNING id
        """), dict(org=seed.ORG, action=action))

    assert "resolved_by" in columns()
    assert "drafted_at" in columns("consultation_notes")
    with seeded_db.begin() as conn:
        old = insert(conn, "child_records_purged")
        for action in ACTIONS:
            insert(conn, action)
        with pytest.raises(IntegrityError), conn.begin_nested():
            insert(conn, "unknown_action")
    command.downgrade(alembic_config, "0046-1")
    try:
        assert "resolved_by" not in columns()
        assert "drafted_at" not in columns("consultation_notes")
        with seeded_db.begin() as conn:
            assert conn.scalar(text("SELECT action FROM events WHERE id=:id"), dict(id=old)) == "child_records_purged"
            for action in ACTIONS:
                with pytest.raises(IntegrityError), conn.begin_nested():
                    insert(conn, action)
    finally:
        command.upgrade(alembic_config, "head")
    assert "resolved_by" in columns()
    assert "drafted_at" in columns("consultation_notes")
    with seeded_db.begin() as conn:
        for action in ACTIONS:
            insert(conn, action)
