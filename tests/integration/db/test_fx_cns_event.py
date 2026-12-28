"""[TEST] 문서 활성화 → 실제 배정 → 원장 검토와 재점검을 확인한다."""

from dataclasses import replace
from datetime import datetime

import pytest
from sqlalchemy import text

from app.core import config, users
from app.core.errors import ApiError
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import event_checks
from app.modules.documents import ingest
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import Incident, Scope
from tests.integration.api.test_a_review_api import decide
from tests.integration.db.test_a_dispatch_store import deadline
from tests.integration.db.test_a_sources import EVENT, ORG, ROOM, TODAY, upload
from tests.integration.db.test_cards import auth
from tests.integration.db.test_pr2fix_int import design_a as design_a


def _report(engine, doc):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT r.id FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            WHERE d.source_id=:doc AND d.work_type='event_check' AND d.status='held'
              AND r.kind='director_report' AND r.purpose='event_check'
        """), dict(doc=str(doc["id"]))).scalar_one()


def _checks(engine):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT d.source_id, e.resolved_at IS NOT NULL, e.has_conflict, e.source_version=d.input_version
            FROM event_checks e JOIN agent_dispatch d ON d.id=e.dispatch_id
            WHERE e.org_id=:org AND e.classroom_id=:room AND e.event_key=:key ORDER BY e.source_version
        """), dict(org=ORG, room=ROOM, key=EVENT)).all()


def _conflict(engine):
    old, _ = upload(f"- {EVENT}: 2026-12-23(금)")
    assert entry.run_source("event_check", old["id"])
    assert _checks(engine) == [(str(old["id"]), False, True, True)]
    return old


@pytest.mark.parametrize("review", ["original", "corrected", "before_check"])
def test_director_recheck_uses_registered_version(seeded_db, db_client, monkeypatch, review):
    old = _conflict(seeded_db)
    new, _ = upload(f"- {EVENT}: 2026-12-23(수)", old=old["id"])
    if review != "before_check":
        assert entry.run_source("event_check", new["id"])
    rid = _report(seeded_db, new if review == "corrected" else old)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert decide(db_client, auth(seed.TEACHER), rid, "recheck").status_code == 404
    assert decide(db_client, auth(seed.DIRECTOR), rid).status_code == 200
    assert _checks(seeded_db) == [(str(old["id"]), False, True, True)]
    for _ in range(2):
        assert decide(db_client, auth(seed.DIRECTOR), rid, "recheck", 2).status_code == 200
    entry.sweep(datetime.now(KST), "api")
    assert _checks(seeded_db) == [(str(old["id"]), True, True, True), (str(new["id"]), False, False, True)]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE work_type='correction'")) == 1
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE source_kind='event_check' AND status='open'"))
        assert conn.scalar(text("""
            SELECT count(*) FROM events WHERE actor_id=:actor AND detail->>'review_id'=:rid
              AND detail->>'review_action'='recheck'
        """), dict(actor=seed.DIRECTOR, rid=str(rid))) == 1
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE purpose='correction' AND card_id IS NOT NULL"))


@pytest.mark.parametrize("case", ["wrong_day", "inactive", "later", "other_event"])
def test_recheck_does_not_authorize_another_source(seeded_db, db_client, case):
    old = _conflict(seeded_db)
    key = "다른행사" if case == "other_event" else EVENT
    weekday = "목" if case == "wrong_day" else "수"
    new, _ = upload(f"- {key}: 2026-12-23({weekday})", old=old["id"])
    assert entry.run_source("event_check", new["id"])
    rid = _report(seeded_db, old)
    assert decide(db_client, auth(seed.DIRECTOR), rid, "recheck").status_code == 200
    if case == "inactive":
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.DIRECTOR))
    if case == "later":
        upload(f"- {EVENT}: 2026-12-24(목)", old=new["id"])
    entry.sweep(datetime.now(KST), "api")
    assert _checks(seeded_db) == [(str(old["id"]), False, True, True)]


@pytest.mark.parametrize("role", ["homeroom", "assistant", "changed", "inactive", "vacant"])
def test_org_notice_executes_as_current_room_staff(seeded_db, role):
    with seeded_db.begin() as conn:
        if role == "assistant":
            conn.execute(text("UPDATE classroom_staff SET is_homeroom=false WHERE classroom_id=:room"),
                         dict(room=seed.CLASS_SUN))
    teacher = users.get_user(seed.TEACHER)
    doc, _ = ingest.upload(teacher, "[TEST] 공지.txt", f"- {EVENT}: 2026-12-23(수)".encode(),
                           "notice", "all", [], TODAY, None)
    assert doc["uploaded_by"] == teacher.id
    with seeded_db.begin() as conn:
        rows = conn.execute(text("""
            SELECT * FROM agent_dispatch WHERE source_kind='event_check' AND source_id=:doc ORDER BY classroom_id
        """), dict(doc=str(doc["id"]))).mappings().all()
        assert [r["teacher_id"] for r in rows] == [teacher.id, None if role == "assistant" else seed.TEACHER_OTHER]
        if role == "changed":
            conn.execute(text("UPDATE classroom_staff SET user_id=:user WHERE classroom_id=:room"),
                         dict(user=seed.TEACHER_AIDE, room=seed.CLASS_SUN))
        if role in ("inactive", "vacant"):
            conn.execute(text("UPDATE users SET is_active=false WHERE id=:teacher"), dict(teacher=seed.TEACHER_OTHER))
        if role == "vacant":
            conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.DIRECTOR))
            with pytest.raises(PermissionError):
                entry._incident(conn, rows[1])
            conn.execute(text("UPDATE users SET is_active=true WHERE id=:id"), dict(id=seed.DIRECTOR))
        assert entry._incident(conn, rows[1]).scope.actor_id == {
            "homeroom": seed.TEACHER_OTHER, "assistant": seed.DIRECTOR, "changed": seed.TEACHER_AIDE,
            "inactive": seed.DIRECTOR, "vacant": seed.DIRECTOR,
        }[role]
    assert entry.run_source("event_check", doc["id"])
    with seeded_db.connect() as conn:
        assert conn.scalars(text("""
            SELECT e.classroom_id FROM event_checks e JOIN agent_dispatch d ON d.id=e.dispatch_id
            WHERE d.source_id=:doc AND d.status='done' ORDER BY e.classroom_id
        """), dict(doc=str(doc["id"]))).all() == [ROOM, seed.CLASS_SUN]


def test_unrelated_teacher_cannot_borrow_an_org_notice_dispatch(seeded_db):
    doc, _ = upload(f"- {EVENT}: 2026-12-23(수)", rooms=[])
    with seeded_db.begin() as conn:
        row = conn.execute(text("""
            SELECT * FROM agent_dispatch WHERE source_id=:doc AND classroom_id=:room
        """), dict(doc=str(doc["id"]), room=seed.CLASS_SUN)).mappings().one()
        claim = store.claim(conn, ORG, row["id"], deadline(conn))
        target = Scope(ORG, seed.CLASS_SUN, seed.TEACHER, TODAY)
        event = Incident(ORG, row["incident_id"], "event_check", doc["id"], row["input_version"], None, target, "[TEST]")
        with pytest.raises(ApiError) as denied:
            event_checks.event_inputs(conn, event, claim, EVENT)
        assert denied.value.status == 404
        assert not conn.scalar(text("SELECT count(*) FROM event_checks"))


def test_legacy_org_notice_stays_unassigned_after_switch(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    teacher = users.get_user(seed.TEACHER)
    args = teacher, "[TEST] 공지.txt", f"- {EVENT}: 2026-12-23(수)".encode(), "notice", "all", [], TODAY, None
    doc, created = ingest.upload(*args)
    response = ingest.view(doc)
    assert created and response["status"] == "active" and response["ingest_status"] == "succeeded"
    assert response["classroom_ids"] == [] and response["conflicts"] == [] and response["chunk_count"] == 1
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    existing, created = ingest.upload(*args)
    assert not created and ingest.view(existing) == response
    assert not entry.run_source("event_check", doc["id"])
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE source_kind='event_check' AND source_id=:doc"),
                               dict(doc=str(doc["id"])))
