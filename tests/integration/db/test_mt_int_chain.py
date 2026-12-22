"""[TEST] 합친 갈래의 사건 허용 목록과 0037까지의 역이전을 검증한다."""

import ast

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.mock import seed
from db.seeds.demo import seed_demo

CHAIN = ("0037", "0038", "0044", "0039", "0040", "0041", "0046", "0047", "0050")


def names(values):
    return set(ast.literal_eval(f"({values},)")) if values else set()


def test_actions_survive_chain_and_round_trip(db_engine, alembic_config):
    scripts = ScriptDirectory.from_config(alembic_config)
    assert scripts.get_heads() == ["0050"], f"통합 head가 하나여야 함: {scripts.get_heads()}"
    modules = [scripts.get_revision(revision).module for revision in CHAIN]
    assert [module.down_revision for module in modules[1:]] == [*CHAIN[:-2], "0049"]
    action_modules = [module for module in modules if hasattr(module, "ACTIONS")]
    for previous, current in zip(action_modules, action_modules[1:]):
        assert names(current.ACTIONS) == names(previous.ACTIONS) | names(getattr(current, "NEW_ACTIONS", ""))

    command.upgrade(alembic_config, "head")
    with db_engine.begin() as conn:
        conn.execute(text("TRUNCATE organizations, purged_orgs CASCADE"))
        seed_demo(conn)
    expected = set().union(*(names(getattr(module, "NEW_ACTIONS", "")) for module in modules))
    assert {"daily_note_regenerated", "consultation_note_uploaded", "dispatch_recovered",
            "memory_deleted", "saved_answer_selected", "saved_answer_approved"} <= expected

    def insert_actions(preserved=()):
        with db_engine.begin() as conn:
            for action in sorted(expected):
                conn.execute(text("""INSERT INTO events(org_id,actor_type,action,detail)
                    VALUES (:org,'system',:action,'{"source":"chain_test"}')"""),
                    dict(org=seed.ORG, action=action))
            rows = conn.execute(text("SELECT action,detail FROM events WHERE detail->>'source'='chain_test'"))
            assert {row.action for row in rows} == expected | set(preserved)
            baseline = conn.scalar(text("""INSERT INTO events(org_id,actor_type,action,detail)
                VALUES (:org,'system','created','{"source":"baseline"}') RETURNING id"""), dict(org=seed.ORG))
        return baseline

    baseline = insert_actions()
    try:
        command.downgrade(alembic_config, "0037")
        with db_engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0037"
            assert conn.scalar(text("SELECT action FROM events WHERE id=:id"), dict(id=baseline)) == "created"
            rows = conn.execute(text("SELECT action,detail FROM events WHERE detail->>'source'='chain_test'"))
            kept = rows.all()
            assert {row.action for row in kept} == {"drafted", "checked"}
            # 내려가도 기록은 지워지지 않고 옛 action으로 남는다(주체·시각·상세 보존).
            assert len(kept) == len(expected)
            assert all(row.detail == {"source": "chain_test"} for row in kept)
            assert not conn.scalar(text("SELECT to_regclass('daily_note_revisions')"))
            assert not conn.scalar(text("SELECT to_regclass('ai_runs')"))
            assert not conn.scalar(text("""SELECT count(*) FROM information_schema.columns
                WHERE table_schema='public' AND (table_name,column_name) IN
                (('requests','risk_reason'),('consultation_notes','drafted_at'),('event_checks','resolved_by'),
                 ('consultation_notes','dispatch_id'))"""))
    finally:
        command.upgrade(alembic_config, "head")
    insert_actions(("drafted", "checked"))
    with db_engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0050"
        assert conn.scalar(text("""SELECT count(*) FROM information_schema.columns
            WHERE table_schema='public' AND (table_name,column_name) IN
            (('requests','risk_reason'),('consultation_notes','drafted_at'),('event_checks','resolved_by'),
                 ('consultation_notes','dispatch_id'))""")) == 4
        details = conn.scalars(text("SELECT detail FROM events WHERE detail->>'source'='chain_test'")).all()
        assert all(detail == {"source": "chain_test"} for detail in details)
