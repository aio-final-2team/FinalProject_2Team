"""[TEST] 사건 허용 목록을 이전 판과 합치고 한 칸씩 되돌린다."""

import ast
import re

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.mock import seed


def names(values):
    return set(ast.literal_eval(f"({values},)")) if values else set()


def allowed(engine):
    with engine.connect() as conn:
        definition = conn.scalar(text("""SELECT pg_get_constraintdef(oid) FROM pg_constraint
            WHERE conrelid='events'::regclass AND conname='events_action_check'"""))
    return set(re.findall("'([^']+)'", definition))


def test_head_keeps_every_added_action(seeded_db, alembic_config):
    scripts = ScriptDirectory.from_config(alembic_config)
    base = scripts.get_revision("0035").module
    expected = names(f"{base.PREVIOUS_ACTIONS},'{base.NEW_ACTION}'")
    for revision in scripts.iterate_revisions("head", "0035"):
        module = revision.module
        expected |= names(getattr(module, "NEW_ACTIONS", ""))
        if hasattr(module, "NEW_ACTION"):
            expected.add(module.NEW_ACTION)
    missing = expected - allowed(seeded_db)
    assert not missing, f"head에서 이전 판의 사건이 사라짐: {sorted(missing)}"


def test_stepwise_downgrade_and_upgrade(seeded_db, alembic_config):
    scripts = ScriptDirectory.from_config(alembic_config)
    head = scripts.get_current_head()
    base = scripts.get_revision("0035").module
    fallback = names(f"{base.PREVIOUS_ACTIONS},'{base.NEW_ACTION}'")
    initial = allowed(seeded_db)
    try:
        for revision in scripts.iterate_revisions(head, "0035"):
            module = revision.module
            if not hasattr(module, "NEW_ACTIONS"):
                continue
            assert allowed(seeded_db) == names(module.ACTIONS)
            added = names(module.NEW_ACTIONS)
            with seeded_db.begin() as conn:
                for action in added:
                    conn.execute(text("""INSERT INTO events(org_id,actor_type,action)
                        VALUES (:org,'system',:action)"""), dict(org=seed.ORG, action=action))
            command.downgrade(alembic_config, module.down_revision)
            # 0049처럼 사건 목록을 건드리지 않는 판은 건너뛰고, 목록이 있는 가장 가까운 아래 판과 비교한다.
            older = (item.module for item in scripts.iterate_revisions(module.down_revision, "0035"))
            expected = next((names(item.ACTIONS) for item in older if hasattr(item, "ACTIONS")), fallback)
            assert allowed(seeded_db) == expected
            with seeded_db.connect() as conn:
                assert not conn.scalar(text("SELECT count(*) FROM events WHERE action=ANY(:actions)"),
                                       dict(actions=list(added)))
    finally:
        command.upgrade(alembic_config, head)
    assert allowed(seeded_db) == initial
