"""[TEST] 기억 사건은 0040 목록을 이어받고 되돌릴 때 제거해요."""
from importlib import import_module

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.mock import seed


def test_memory_actions_roundtrip(seeded_db, alembic_config):
    module = import_module('apps.api.migrations.versions.0041_memory_audit')
    assert module.down_revision == '0040'
    assert module.ACTIONS.startswith(module.previous.ACTIONS + ',')
    with seeded_db.begin() as c:
        for action in ('memory_deleted','saved_answer_selected','saved_answer_approved'):
            c.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system',:action)"),
                      dict(org=seed.ORG, action=action))
    command.downgrade(alembic_config, '0040')
    with seeded_db.begin() as c:
        assert c.scalar(text("SELECT count(*) FROM events WHERE action='memory_deleted'")) == 0
        with pytest.raises(IntegrityError), c.begin_nested():
            c.execute(text("INSERT INTO events(org_id,actor_type,action) VALUES (:org,'system','memory_deleted')"),
                      dict(org=seed.ORG))
    command.upgrade(alembic_config, 'head')
