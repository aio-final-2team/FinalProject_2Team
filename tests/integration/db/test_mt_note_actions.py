"""[TEST] 0039에서 새 사건 두 종류를 쓰고, 되돌릴 때도 이미 남긴 이력은 보존한다."""

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.mock import seed

ACTIONS = ("daily_note_regenerated", "daily_note_check_resolved")


def test_action_round_trip(seeded_db, alembic_config):
    def insert(conn, action):
        return conn.scalar(text("""INSERT INTO events(org_id, actor_type, action)
            VALUES (:org,'agent',:action) RETURNING id"""), dict(org=seed.ORG, action=action))

    with seeded_db.begin() as conn:
        ids = [insert(conn, action) for action in (*ACTIONS, "child_records_purged")]
    command.downgrade(alembic_config, "0039-1")
    try:
        with seeded_db.begin() as conn:
            rows = conn.execute(text("SELECT action,detail FROM events WHERE id=ANY(:ids) ORDER BY id"),
                                {"ids": ids}).all()
            assert [r.action for r in rows] == ["drafted", "checked", "child_records_purged"]
            assert all(r.detail == {} for r in rows)
            for action in ACTIONS:
                with pytest.raises(IntegrityError, match="events_action_check"), conn.begin_nested():
                    insert(conn, action)
    finally:
        command.upgrade(alembic_config, "head")
    with seeded_db.begin() as conn:
        for action in ACTIONS:
            assert insert(conn, action)
        with pytest.raises(IntegrityError, match="events_action_check"), conn.begin_nested():
            insert(conn, "invalid_action")
