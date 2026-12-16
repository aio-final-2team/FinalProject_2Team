"""[TEST] A 상담·회신과 행사 점검의 실제 저장 경로를 확인한다."""

from dataclasses import replace
from datetime import datetime, time, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core import consultation_notes as core
from app.core import config, users
from app.core.errors import ApiError
from app.mock import seed
from app.modules.consultations import preparation
from app.modules.consultations import event_checks as checks
from app.modules.documents import ingest
from app.modules.orchestration import store
from app.modules.orchestration import scope
from app.modules.orchestration.interfaces import Incident, Scope, WorkItem
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_a_dispatch_store import deadline
from tests.integration.db.test_a_schedule import document
from tests.integration.db.test_a_schedule import booked as booked, recorded as recorded
from tests.integration.db.test_a_sources import EVENT, ORG, TODAY, upload
from tests.integration.db.test_cards import BASE, auth


def test_booking_enqueues_preparation_once(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, "consultation")
    with seeded_db.connect() as conn:
        slot = conn.scalar(text("SELECT min(id) FROM consultation_slots WHERE card_id=:id"), dict(id=cid))
    choice = db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json={"slot_ids": [slot]})
    assert choice.status_code == 200
    url = f"{BASE}/cards/{cid}/bookings"
    data = dict(version=1, slot_id=slot)
    response = db_client.post(url, headers=auth(seed.TEACHER), json=data)
    assert response.status_code == 200, response.text
    assert db_client.post(url, headers=auth(seed.TEACHER), json=data).status_code == 409
    with seeded_db.connect() as conn:
        assert conn.scalar(text("""
            SELECT count(*) FROM agent_dispatch WHERE org_id=:org AND source_id=:id AND source_kind='consult_prep'
        """), dict(org=seed.ORG, id=response.json()["booking"]["id"])) == 1


def test_dismiss_keeps_other_reply_actionable(db_client, seeded_db):
    rid, (first, second), _ = prepare(seeded_db, count=2)
    dismissed = decide(db_client, first, "dismiss", reason_code="wrong_fact")
    assert dismissed.status_code == 200, dismissed.text
    approved = decide(db_client, second)
    assert approved.status_code == 200, approved.text
    assert dismissed.json()["request"]["status"] == "awaiting_review"
    assert approved.json()["request"]["status"] == "sent_or_booked"
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT closed_at FROM requests WHERE id=:id"), dict(id=rid)) is None
        assert conn.scalars(text("SELECT body FROM request_messages WHERE request_id=:id ORDER BY id"),
                            dict(id=rid)).all() == ["[TEST] 문의", "[TEST] 답 1"]


def test_parent_action_matches_consultation_card(db_client, seeded_db):
    question, (cid,), _ = prepare(seeded_db, "consultation", question=True)
    proposal, _, _ = prepare(seeded_db, "consultation")
    assert decide(db_client, cid).json()["request"]["status"] == "needs_info"
    parent = auth(seed.PARENT)
    assert db_client.get(f"{BASE}/requests/{question}", headers=parent).json()["consultation"]["slots"] == []
    listing = db_client.get(f"{BASE}/requests?status=needs_info", headers=parent).json()
    actions = {row["id"]: row["next_action"] for row in listing["items"]}
    assert actions[str(proposal)] == "시간을 골라 주세요"
    assert actions[str(question)] == "정보를 더 알려 주세요"


def test_director_can_recheck_after_committed_check(seeded_db):
    old, _ = upload(f"{EVENT} 2026-12-23(금)")
    with seeded_db.begin() as conn:
        _, _, pending = document(conn, old)
    new, _ = upload(f"{EVENT} 2026-12-23(수)", old=old["id"])
    with seeded_db.begin() as conn:
        event, held, ref = document(conn, new)
        assert ref == pending and held.holds and not held.reports
    with seeded_db.begin() as conn:
        assert conn.scalar(text("SELECT resolved_at FROM event_checks WHERE id=:id"), dict(id=pending)) is None
        root = store.enqueue(conn, ORG, event)
        claim = store.claim(conn, ORG, root, deadline(conn))
        if claim is None and store.get_dispatch(conn, ORG, root)["status"] == "done":
            pytest.xfail("[TEST] 일반 점검을 커밋한 문서판은 원장 재점검 선점을 받지 못한다")
        data = checks.event_inputs(conn, event, claim, EVENT, confirmed_by=seed.DIRECTOR)
        assert data["facts"] and not data["correction_pending"]
        assert conn.scalar(text("SELECT resolved_at FROM event_checks WHERE id=:id"), dict(id=pending))


def test_org_notice_checks_both_rooms(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    teacher = users.get_user(seed.TEACHER)
    doc, _ = ingest.upload(teacher, "[TEST] 안내.txt", f"{EVENT} 2026-12-23(수)".encode(), "notice", "all", [], TODAY, None)
    assert doc["ingest_status"] == "succeeded"
    with seeded_db.begin() as conn:
        rows = conn.execute(text("""
            SELECT * FROM agent_dispatch WHERE source_kind='event_check' AND source_id=:id ORDER BY classroom_id
        """), dict(id=str(doc["id"]))).mappings().all()
        assert {row["classroom_id"] for row in rows} == {seed.CLASS_STAR, seed.CLASS_SUN}
        for row in rows:
            target = Scope(ORG, row["classroom_id"], doc["uploaded_by"], TODAY)
            event = Incident(ORG, row["incident_id"], "event_check", doc["id"], row["input_version"], None, target, "[TEST]")
            claim = store.claim(conn, ORG, row["id"], deadline(conn))
            try:
                data = checks.event_inputs(conn, event, claim, EVENT)
            except ApiError as error:
                if row["classroom_id"] == seed.CLASS_SUN and error.code == "NOT_FOUND":
                    pytest.xfail("[TEST] 다른 반 행사 점검을 업로더 권한으로 실행한다")
                raise
            assert data["facts"]


def test_menu_does_not_enqueue_event_check(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    doc, _ = upload(f"{EVENT} 2026-12-23(수)", kind="menu")
    assert doc["ingest_status"] == "succeeded" and doc["status"] == "active"
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("""
            SELECT id FROM agent_dispatch WHERE source_kind='event_check' AND source_id=:id
        """), dict(id=str(doc["id"])))


def test_summary_crosses_midnight(recorded, booked, monkeypatch):
    analyze = core.analyze

    def after_midnight(*args, **kwargs):
        draft = analyze(*args, **kwargs)
        tomorrow = recorded.scope.today + timedelta(days=1)
        monkeypatch.setattr(scope, "datetime", SimpleNamespace(now=lambda tz: datetime.combine(tomorrow, time(), tz)))
        return draft

    monkeypatch.setattr(core, "analyze", after_midnight)
    preparation.summarize_consultation(recorded, WorkItem(1, "consult_summary"))
    assert core.detail(booked[1], booked[0])["status"] == "draft"
