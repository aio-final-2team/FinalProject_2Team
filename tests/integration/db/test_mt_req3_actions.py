"""[TEST] 배정 회수와 재초안은 기존 CHECK를 유지하며 정식 이력으로 쓴다."""

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.mock import seed


def test_action_round_trip(seeded_db, alembic_config):
    def insert(conn, name):
        detail = conn.scalar(text("""INSERT INTO events(org_id,actor_type,action,detail)
            VALUES (:org,'system',:action,'{}') RETURNING detail"""), dict(org=seed.ORG, action=name))
        assert "[TEST] 본문" not in str(detail)

    actions = ("dispatch_recovered", "review_redrafted")
    with seeded_db.begin() as conn:
        for action in (*actions, "child_records_purged"):
            insert(conn, action)
        with pytest.raises(IntegrityError), conn.begin_nested():
            insert(conn, "not_registered")
    try:
        command.downgrade(alembic_config, "0039")
        with seeded_db.begin() as conn:
            insert(conn, "child_records_purged")
            for action in actions:
                with pytest.raises(IntegrityError), conn.begin_nested():
                    insert(conn, action)
    finally:
        command.upgrade(alembic_config, "head")
    with seeded_db.begin() as conn:
        for action in actions:
            insert(conn, action)
