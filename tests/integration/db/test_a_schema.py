"""[TEST] A 배정·검토 스키마의 왕복, 원 경계와 중복 방지."""

from itertools import product
from typing import get_args
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import func, inspect, select, table, text
from sqlalchemy.exc import IntegrityError

from app.core.pii_fields import pii_text

from agents.graphs.role_policy import ReviewKind
from agents.graphs.work_types import ROUTES, Role, WorkType
from app.mock import seed
from app.modules.notifications import audit as notification_audit
from app.modules.orchestration.interfaces import HoldCode
from db.seeds.consultations import seed_consultations
from db.seeds.demo import seed_demo
from tests.integration.db.test_migrations import CATALOG_0037, CATALOG_0038, HEAD_CATALOG, catalog, schema_dump

pytestmark = pytest.mark.usefixtures('pii_migration_vectors')

WORK = {"agent_dispatch", "agent_holds"}
REVIEWS = {"agent_reviews", "event_checks"}


def tables(conn):
    return set(inspect(conn).get_table_names(schema="public")) - {"alembic_version"}


def test_empty_round_trip(db_engine, alembic_config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "0035")
    with db_engine.connect() as conn:
        assert dict(catalog(conn)) == {"tables": 57, "views": 2, "triggers": 2, "foreign_keys": 124, "columns": 521}
        original = tables(conn)
    before = schema_dump()
    command.upgrade(alembic_config, "0036")
    middle = schema_dump()
    with db_engine.connect() as conn:
        assert tables(conn) == original | WORK
    command.upgrade(alembic_config, "0037")
    after = schema_dump()
    with db_engine.connect() as conn:
        assert tables(conn) == original | WORK | REVIEWS
        assert dict(catalog(conn)) == CATALOG_0037
    command.upgrade(alembic_config, "0038")
    transcripts = schema_dump()
    with db_engine.connect() as conn:
        assert dict(catalog(conn)) == CATALOG_0038
    command.upgrade(alembic_config, "head")
    latest = schema_dump()
    with db_engine.connect() as conn:
        assert dict(catalog(conn)) == HEAD_CATALOG
    command.downgrade(alembic_config, "0038")
    assert schema_dump() == transcripts
    command.downgrade(alembic_config, "0037")
    assert schema_dump() == after
    command.downgrade(alembic_config, "0036")
    assert schema_dump() == middle
    command.downgrade(alembic_config, "0035")
    assert schema_dump() == before
    command.upgrade(alembic_config, "head")
    assert schema_dump() == latest


def test_existing_rows_unchanged(db_engine, alembic_config, monkeypatch):
    def counts(conn):
        return {name: conn.scalar(select(func.count()).select_from(table(name))) for name in tables(conn)}

    # [TEST] 0035 스키마에는 알림 미룸 사건(0046)이 없어요. 근무 시간 밖에 시드를 넣어도 옛 판에 그 기록을 쓰지 않게 해요.
    monkeypatch.setattr(notification_audit, "deferred", lambda *_, **__: None)
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "0035")
    with db_engine.begin() as conn:
        seed_demo(conn, write_media=False)
        seed_consultations(conn)
        before = counts(conn)
        assert before["requests"] and before["cards"]
    for revision, extra in (("0036", WORK), ("0037", WORK | REVIEWS)):
        command.upgrade(alembic_config, revision)
        with db_engine.connect() as conn:
            assert counts(conn) == before | dict.fromkeys(extra, 0)
    with db_engine.begin() as conn:
        dispatch(conn)
    for revision, extra in (("0036", {"agent_dispatch": 1, "agent_holds": 0}), ("0035", {})):
        command.downgrade(alembic_config, revision)
        with db_engine.connect() as conn:
            assert counts(conn) == before | extra
    command.upgrade(alembic_config, "head")


@pytest.fixture
def conn(seeded_db):
    with seeded_db.begin() as connection:
        yield connection


def dispatch(conn, *, incident=None, seq=1, work="inquiry", role="reply", room=seed.CLASS_STAR, version=1):
    return conn.scalar(text("""
        INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,
                                   source_kind,source_id,classroom_id,trace_id)
        VALUES (:org,:incident,:version,:seq,:work,:role,'request','123',:room,'[TEST]') RETURNING id
    """), dict(org=seed.ORG, incident=incident or uuid4(), version=version, seq=seq, work=work, role=role, room=room))


def reject(conn, state, sql, **params):
    with pytest.raises(IntegrityError) as exc, conn.begin_nested():
        conn.execute(text(sql) if isinstance(sql, str) else sql, params)
    assert exc.value.orig.sqlstate == state


def test_dispatch_key_and_classification(conn):
    incident = uuid4()
    for fields in (dict(seq=None, work=None, role=None), {}):
        dispatch(conn, incident=incident, **fields)
        with pytest.raises(IntegrityError) as exc, conn.begin_nested():
            dispatch(conn, incident=incident, **fields)
        assert exc.value.orig.sqlstate == "23505"
    dispatch(conn, incident=incident, seq=2)
    dispatch(conn, incident=incident, version=2)
    dispatch(conn, incident=incident, work="complaint")
    for change in ("seq=NULL", "role=NULL", "work_type=NULL", "evidence_start=1,evidence_end=1"):
        reject(conn, "23514", f"UPDATE agent_dispatch SET {change} WHERE seq=1")


def test_hold_release_and_reopen(conn):
    item = dispatch(conn)
    add = pii_text("INSERT INTO agent_holds(org_id,dispatch_id,code,reason) VALUES (:org,:item,:code,:reason)",
                   writes={"reason": "agent_holds.reason"}, defaults={"reason": "[TEST]"})
    params = dict(org=seed.ORG, item=item, code="H2")
    conn.execute(add, params)
    reject(conn, "23505", add, **params)
    conn.execute(add, params | {"code": "H3"})
    reject(conn, "23514", "UPDATE agent_holds SET released_at=now()")
    conn.execute(text("UPDATE agent_holds SET released_by=:teacher,released_at=now() WHERE code='H2'"),
                 {"teacher": seed.TEACHER})
    conn.execute(add, params)
    assert conn.scalar(text("SELECT count(*) FROM agent_holds WHERE released_at IS NULL")) == 2


REVIEW = """
    INSERT INTO agent_reviews(org_id,dispatch_id,incident_id,input_version,seq,classroom_id,role,kind,purpose)
    SELECT org_id,id,incident_id,input_version,seq,classroom_id,role,:kind,:purpose
    FROM agent_dispatch WHERE id=:item RETURNING id
"""


def test_org_and_dispatch_boundaries(conn):
    item = dispatch(conn)
    reject(conn, "23503", "UPDATE agent_dispatch SET classroom_id=:room", room=seed.NEIGHBORHOOD_CLASS)
    reject(conn, "23503", pii_text("INSERT INTO agent_holds(org_id,dispatch_id,code,reason) VALUES (:org,:id,'H1',:reason)",
           writes={"reason": "agent_holds.reason"}, defaults={"reason": "[TEST]"}),
           org=seed.NEIGHBORHOOD_ORG, id=item)
    conn.execute(text(REVIEW), dict(item=item, kind="reply_draft", purpose="reply"))
    reject(conn, "23503", "UPDATE agent_reviews SET child_id=:child", child=seed.NEIGHBORHOOD_CHILD)
    reject(conn, "23503", "UPDATE agent_reviews SET assignee_id=:teacher", teacher=seed.NEIGHBORHOOD_PARENT)
    reject(conn, "23503", "UPDATE agent_reviews SET input_version=input_version+1")
    reject(conn, "23503", "UPDATE agent_reviews SET classroom_id=:room", room=seed.CLASS_SUN)


def test_one_open_correction_across_incidents(conn):
    def item(room):
        return dispatch(conn, room=room, work="event_check", role="schedule")

    from app.core.field_crypto import blind_index
    from db.seeds.pii import seed_text
    def params(value):
        return dict(value, event_index=blind_index(value["event"], field='event_checks.event_key', normalize=lambda v:v))
    add = """
        INSERT INTO event_checks(org_id,dispatch_id,classroom_id,event_key,event_key_index,facts,conflicts,source_version)
        SELECT org_id,id,classroom_id,:event,:event_index,'[]',CAST(:conflicts AS jsonb),1 FROM agent_dispatch WHERE id=:item
        RETURNING has_conflict
    """
    first = dict(item=item(seed.CLASS_STAR), event="trip", conflicts='[{"date":"2026-12-16"}]')
    second = first | {"item": item(seed.CLASS_STAR)}
    assert conn.scalar(seed_text(conn, add, writes={"event":'event_checks.event_key',"conflicts":'event_checks.conflicts'}), params(first)) is True
    reject(conn, "23505", seed_text(conn, add, writes={"event": "event_checks.event_key", "conflicts": "event_checks.conflicts"}), **params(second))
    assert conn.scalar(seed_text(conn, add, writes={"event":'event_checks.event_key',"conflicts":'event_checks.conflicts'}), params(second | {"conflicts": "[]"})) is False
    conn.execute(seed_text(conn, add, writes={"event":'event_checks.event_key',"conflicts":'event_checks.conflicts'}), params(second | {"event": "concert"}))
    conn.execute(seed_text(conn, add, writes={"event":'event_checks.event_key',"conflicts":'event_checks.conflicts'}), params(first | {"item": item(seed.CLASS_SUN)}))
    conn.execute(text("UPDATE event_checks SET resolved_at=now() WHERE dispatch_id=:item"), params(first))
    assert conn.scalar(seed_text(conn, add, writes={"event":'event_checks.event_key',"conflicts":'event_checks.conflicts'}), params(second)) is True


def test_review_null_child_and_edit_version(conn):
    incident = uuid4()
    params = dict(item=dispatch(conn, incident=incident), kind="reply_draft", purpose="reply")
    conn.execute(text(REVIEW), params)
    conn.execute(text("UPDATE agent_reviews SET version=2,status='approved'"))
    reject(conn, "23505", REVIEW, **params)
    other = dispatch(conn, incident=incident, work="complaint")
    reject(conn, "23505", REVIEW, **(params | {"item": other}))
    conn.execute(text(REVIEW), params | {"purpose": "correction"})
    conn.execute(text("UPDATE agent_reviews SET child_id=:child WHERE purpose='reply'"), {"child": seed.CHILD})
    conn.execute(text(REVIEW), params)
    assert conn.scalar(text("SELECT count(*) FROM agent_reviews")) == 3


def test_consultation_expiry_preserves_review(conn):
    seed_consultations(conn)
    note = conn.scalar(text("""
        INSERT INTO consultation_notes(org_id,booking_id,created_by,audio_path)
        SELECT org_id,id,teacher_id,'[TEST]' FROM consultation_bookings LIMIT 1 RETURNING id
    """))
    item = dispatch(conn, work="consult_summary", role="schedule")
    conn.execute(text(REVIEW), dict(item=item, kind="consult_summary", purpose="summary"))
    conn.execute(text("UPDATE agent_reviews SET consultation_note_id=:id"), {"id": note})
    conn.execute(text("DELETE FROM consultation_notes WHERE id=:id"), {"id": note})
    assert conn.execute(text("SELECT org_id,consultation_note_id FROM agent_reviews")).one() == (seed.ORG, None)


def test_daily_note_and_card_deletion_clear_only_links(conn):
    params = dict(org=seed.ORG, room=seed.CLASS_STAR, author=seed.TEACHER, child=seed.CHILD)
    params["batch"] = conn.scalar(text("""
        INSERT INTO daily_note_inputs(org_id,classroom_id,author_id,note_date)
        VALUES (:org,:room,:author,'2026-12-16') RETURNING id
    """), params)
    params["note"] = conn.scalar(text("""
        INSERT INTO daily_notes(org_id,input_id,child_id,note_date)
        VALUES (:org,:batch,:child,'2026-12-16') RETURNING id
    """), params)
    params["card"] = conn.scalar(text("""
        INSERT INTO cards(org_id,kind,subject_type,subject_id)
        VALUES (:org,'daily_note','daily_note_batch',:batch) RETURNING id
    """), params)
    item = dispatch(conn, work="daily_note", role="note")
    conn.execute(text(REVIEW), dict(item=item, kind="daily_note", purpose="draft"))
    conn.execute(text("UPDATE agent_reviews SET child_id=:child,card_id=:card,daily_note_id=:note"), params)
    conn.execute(text("DELETE FROM cards WHERE id=:card"), params)
    conn.execute(text("DELETE FROM daily_notes WHERE id=:note"), params)
    row = conn.execute(text("SELECT org_id,child_id,card_id,daily_note_id FROM agent_reviews")).one()
    assert row == (seed.ORG, seed.CHILD, None, None)


def test_contract_checks(conn):
    def values(name):
        sql = conn.scalar(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname=:name"),
                          {"name": name})
        return set(sql.split("'")[1::2])

    assert values("agent_holds_code_check") == set(HoldCode)
    assert values("agent_reviews_kind_check") == set(get_args(ReviewKind))
    assert values("agent_reviews_status_check") == values("cards_status_check")
    assert values("agent_dispatch_status_check") == {"open", "done", "held", "failed", "escalated"}
    assert values("agent_dispatch_route") == set(get_args(WorkType)) | set(get_args(Role))
    for work, role in product(get_args(WorkType), get_args(Role)):
        if ROUTES[work] == role:
            dispatch(conn, work=work, role=role)
        else:
            with pytest.raises(IntegrityError) as exc, conn.begin_nested():
                dispatch(conn, work=work, role=role)
            assert exc.value.orig.diag.constraint_name == "agent_dispatch_route"
