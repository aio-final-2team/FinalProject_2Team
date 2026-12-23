"""[TEST] A 상담·회신과 행사 점검의 실제 저장 경로를 확인한다."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, time, timedelta
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents.graphs.dispatch import _save
from app.core import config, consultation_notes as core, users
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.consultations import commands as schedule, event_checks as checks, ports, preparation
from app.modules.daily_notes import ports as notes
from app.modules.documents import ingest
from app.modules.orchestration import scope, store
from app.modules.orchestration.interfaces import CardDraft, Incident, RoleResult, Scope, WorkItem
from app.modules.requests import commands as intake
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_a_dispatch_store import assign, deadline
from tests.integration.db.test_a_schedule import booked as booked, document, recorded as recorded
from tests.integration.db.test_a_sources import EVENT, ORG, TODAY, upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_care_read import agent as agent, run_note, submit
from tests.integration.db.test_consultations import future_day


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
    detail = db_client.get(f"{BASE}/requests/{question}", headers=parent).json()
    assert detail["consultation"]["slots"] == []
    listing = db_client.get(f"{BASE}/requests?status=needs_info", headers=parent).json()
    actions = {row["id"]: row["next_action"] for row in listing["items"]}
    assert actions[str(proposal)] == "시간을 골라 주세요"
    assert actions[str(question)] == "정보를 더 알려 주세요"
    # 고를 시간이 없으면 상세·처리 단계·목록·알림이 모두 시간을 고르라고 하지 않는다.
    labels = {row["id"]: row["status_label"] for row in listing["items"]}
    assert (labels[str(proposal)], labels[str(question)]) == ("시간을 골라 주세요", "정보가 더 필요해요")
    assert detail["request"]["status_label"] == detail["timeline"][-1]["label"] == "정보가 더 필요해요"
    with seeded_db.connect() as conn:
        # 되묻는 글을 보냈을 때 나간 알림을 본다.
        assert conn.scalar(text("SELECT body FROM notifications WHERE request_id=:id AND kind='needs_info' ORDER BY id DESC LIMIT 1"),
                           dict(id=question)) == "정보가 더 필요해요"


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
            data = checks.event_inputs(conn, event, claim, EVENT)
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


def test_proposal_redelivery_during_dispatch_save(seeded_db):
    with seeded_db.begin() as conn:
        req, _ = intake.intake(conn, users.get_user(seed.PARENT), design="a", type="consultation",
                               child_id=seed.CHILD, body="[TEST] 상담", client_request_id=str(uuid4()), trace_id="[TEST]")
        rid = req["id"]
        target = Scope(ORG, seed.CLASS_STAR, seed.PARENT, TODAY, seed.TEACHER, seed.CHILD, seed.PARENT)
        version = intake.messages(conn, ORG, rid)[0]["id"]
        event = Incident(ORG, rid, "request", rid, version, "consultation", target, "[TEST]")
        item = WorkItem(1, "consultation")
        key, = assign(conn, event, item)
        claim = store.claim(conn, ORG, key, deadline(conn))
        slots = ports.available(conn, ORG, req, seed.TEACHER, future_day(), {})
        draft = CardDraft("consult_slots", "consultation", {"slots": slots})
    with seeded_db.connect() as other, ThreadPoolExecutor(1) as pool:
        pid = other.scalar(text("SELECT pg_backend_pid()"))
        other.commit()

        def redeliver():
            with other.begin():
                other.execute(text("SET LOCAL lock_timeout='10s'"))
                return schedule.save_proposal(other, ORG, key, draft)

        def complete(conn, *args):
            nonlocal delivery
            store.complete(conn, *args)
            delivery = pool.submit(redeliver)
            # 재전달이 실제 잠금을 기다릴 때 감독 저장을 이어간다.
            until = monotonic() + 5
            while not conn.scalar(text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))"), dict(pid=pid)):
                assert monotonic() < until and not delivery.done()
                sleep(0.01)

        delivery = None
        owners = SimpleNamespace(transaction=seeded_db.begin, requests=intake, store=SimpleNamespace(complete=complete, summarize=store.summarize),
                                 cards=SimpleNamespace(save_card=schedule.save_proposal, save_review=cards.save_review))
        _save(owners, event, claim, RoleResult(item, (draft,)), {})
        cid = delivery.result()
    with seeded_db.connect() as conn:
        assert conn.scalars(text("SELECT id FROM cards WHERE request_id=:id"), dict(id=rid)).all() == [cid]
        assert conn.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id"), dict(id=cid)) == len(slots)


def test_expired_care_worker_cannot_write_after_reclaim(db_client, seeded_db, agent, monkeypatch):
    rid = submit(db_client, "pickup", "[TEST] 오늘은 할머니가 데리러 가요.")
    agent.answer = {"pickup_relation": "할머니"}
    review = notes.review_care

    def resume(conn, org, event, item, prepared):
        with seeded_db.begin() as recovery:
            work, = store.list_items(recovery, org, event.incident_id, event.input_version)
            assert work["attempt"] == 1
            assert store.recover_expired(recovery, org, work["lease_until"]) == [work["id"]]
            assert store.claim(recovery, org, work["id"], deadline(recovery)).attempt == 2
        return review(conn, org, event, item, prepared)

    monkeypatch.setattr(notes, "review_care", resume)
    with pytest.raises(ExceptionGroup) as failed:
        run_note(rid)
    assert failed.value.subgroup(ValueError) and "유효한 선점" in str(failed.value.exceptions[0])
    with seeded_db.connect() as conn:
        detail = conn.scalar(text("SELECT care_detail FROM requests WHERE id=:id"), dict(id=rid))
        assert not detail.get("pickup_relation")
