"""[TEST] PR2 리뷰에서 막혔던 접수를 PR3의 실제 백그라운드 작업으로 처리한다."""

from db.seeds.pii import seed_text


from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import Mock

import anyio
import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text

from agents import consultations
from agents.graphs import dispatch
from app import backend
from app.core import config, jobs, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import commands as schedule
from app.modules.orchestration import entry
from app.modules.requests import commands, runner
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import QUESTION, QUOTE, model
from tests.integration.db.test_a_schedule import booked as booked
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_request_lock_timeout import cards_of, queued


@pytest.fixture(autouse=True)
def design_a(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)


@pytest.fixture
def evidence(seeded_db, monkeypatch):
    upload(f"{EVENT} {QUOTE}")

    def write(data):
        chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])

    model(monkeypatch, write)


def test_reply_approval(db_client, seeded_db, evidence):
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert (card["kind"], card["status"]) == ("reply_draft", "pending")
    assert card["check_result"]["passed"]
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "awaiting_review"
        assert len(commands.messages(conn, seed.ORG, rid)) == 1
        assert conn.scalar(seed_text(conn, "SELECT quote FROM card_evidence WHERE card_id=:id", reads=('card_evidence.quote',)), dict(id=card["id"])) == QUOTE
    response = decide(db_client, card["id"])
    assert response.status_code == 200, response.text
    assert response.json()["request"]["status"] == "sent_or_booked"


def test_urgent_report_instruction(db_client, seeded_db):
    rid, tasks = queued("[TEST] 아이가 다쳤어요")
    anyio.run(tasks)
    report, = cards_of(seeded_db, rid)
    assert (report["kind"], report["status"]) == ("director_report", "pending")
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        assert (req["risk_level"], req["status"]) == ("urgent", "escalated")
    response = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                              json=dict(version=1, instruction="[TEST] 직접 확인 후 회신해 주세요."))
    assert response.status_code == 200, response.text
    assert response.json()["request"]["status"] == "awaiting_review"
    reply, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
    assert reply["draft"]["text"] == ""
    approved = decide(db_client, reply["id"], "edit_approve", edited_content={"text": "[TEST] 직접 확인했어요."})
    assert approved.status_code == 200, approved.text


def test_consult_slots_use_save_proposal(seeded_db, monkeypatch):
    save = Mock(wraps=schedule.save_proposal)
    monkeypatch.setattr(schedule, "save_proposal", save)
    day = future_day()
    rid, tasks = queued(f"[TEST] {day} 상담 희망", "consultation")
    anyio.run(tasks)
    save.assert_called_once()
    card, = cards_of(seeded_db, rid)
    assert card["kind"] == "consult_slots" and "slots" not in card["draft"]
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "needs_info"
        slots = conn.scalars(text("""
            SELECT lower(period) FROM consultation_slots WHERE card_id=:id AND status='proposed' ORDER BY rank
        """), dict(id=card["id"])).all()
    assert slots == [s["start"] for s in save.call_args.args[-1].payload["slots"]]
    assert 1 <= len(slots) <= 3 and all(start.astimezone(KST).date() == day for start in slots)


def test_missing_card_requeues_only_a_dispatch(db_client, seeded_db, evidence, monkeypatch):
    rid, delayed = queued(QUESTION)
    with seeded_db.connect() as conn:
        root, = dispatches(conn, rid)
        assert root["status"] == "open"
    monkeypatch.setattr(runner, "settings", replace(runner.settings, run_in="api"))
    request_job = Mock(wraps=runner.run_request)
    monkeypatch.setattr(runner, "run_request", request_job)
    runner.sweep_missing_cards(datetime.now(KST) + timedelta(minutes=6))
    # 같은 회차에 시드의 legacy 접수도 복구될 수 있다.
    assert rid not in [call.args[0] for call in request_job.call_args_list]
    card, = cards_of(seeded_db, rid)
    with seeded_db.connect() as conn:
        assert conn.scalars(text("""
            SELECT detail->>'dispatch_id' FROM events WHERE request_id=:id AND action='agent_requeued'
        """), dict(id=rid)).all() == [str(root["id"])]
        assert conn.execute(text("""
            SELECT d.input_version, d.status FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            WHERE r.card_id=:id
        """), dict(id=card["id"])).one() == (root["input_version"], "done")
    anyio.run(delayed)
    assert [c["id"] for c in cards_of(seeded_db, rid)] == [card["id"]]
    assert decide(db_client, card["id"]).status_code == 200


def test_pickup_and_followup_run_on_each_message(seeded_db):
    rid, tasks = queued("[TEST] 오늘 일찍 데려갈게요", "pickup")
    anyio.run(tasks)

    def check_reviews(count):
        with seeded_db.connect() as conn:
            versions = [m["id"] for m in commands.messages(conn, seed.ORG, rid)]
            assert len(versions) == count
            rows = conn.execute(text("""
                SELECT d.input_version, d.status, r.kind FROM agent_dispatch d
                JOIN agent_reviews r ON r.dispatch_id=d.id
                WHERE d.incident_id=:id AND d.work_type='pickup' ORDER BY d.input_version
            """), dict(id=rid)).all()
            assert rows == [(v, "done", "needs_info") for v in versions]

    check_reviews(1)
    followup = BackgroundTasks()
    backend.request_actions.message(users.get_user(seed.PARENT), rid, "[TEST] 오후 세 시예요", background_tasks=followup)
    anyio.run(followup)
    check_reviews(2)


def test_document_sweep_runs_event_check(seeded_db):
    day = future_day()
    doc, _ = upload(f"- {EVENT}: {day}")
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT status, seq FROM agent_dispatch WHERE source_kind='event_check' AND source_id=:id
        """), dict(id=str(doc["id"]))).one() == ("open", None)
    now = datetime.now(KST) + entry.INTERVAL
    assert entry.sweep(now, "api") == 1
    with seeded_db.connect() as conn:
        check = conn.execute(seed_text(conn, """
            SELECT d.status, e.event_key, e.facts FROM event_checks e JOIN agent_dispatch d ON d.id=e.dispatch_id
            WHERE d.source_id=:id AND d.work_type='event_check' AND e.source_version=d.input_version
        """, reads=('event_checks.event_key', 'event_checks.facts')), dict(id=str(doc["id"]))).one()
        assert (check.status, check.event_key) == ("done", EVENT)
        assert [fact["date"] for fact in check.facts] == [day.isoformat()]
    assert entry.sweep(now + entry.INTERVAL, "api") == 0


def test_recording_upload_creates_summary_draft(db_client, seeded_db, booked):
    bid, teacher = booked
    url = f"{BASE}/consultations/{bid}"
    audio = (consultations.FIXTURES / "consult-01.mp3").read_bytes()
    response = db_client.post(f"{url}/recordings", headers=auth(teacher.id), data={"virtual": "true"},
                              files={"file": ("consult-01.mp3", audio, "audio/mpeg")})
    assert response.status_code == 202, response.text
    pending = response.json()
    assert pending["status"] == "pending"
    result = db_client.get(f"{url}/note", headers=auth(teacher.id))
    assert result.status_code == 200, result.text
    note = result.json()
    assert (note["id"], note["status"]) == (pending["id"], "draft")
    assert note["content"]["summary"] and not note["confirmed_at"]
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT d.status, r.assignee_id FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id
            WHERE d.source_kind='consult_summary' AND d.source_id=:id AND r.consultation_note_id=CAST(:id AS uuid)
        """), dict(id=note["id"])).one() == ("done", teacher.id)


def test_new_message_before_save_discards_old_reply(seeded_db, evidence, monkeypatch):
    rid, tasks = queued(QUESTION)
    followup = BackgroundTasks()
    save = dispatch._save

    def add_message_then_save(ports, event, claim, result, inputs):
        # 답변 담당의 마지막 판 검사가 끝났고 감독의 저장 트랜잭션은 아직 시작되지 않았다.
        draft, = result.cards
        assert draft.kind == "reply_draft" and draft.payload["check_result"]["passed"]
        backend.request_actions.message(users.get_user(seed.PARENT), rid, "[TEST] 아이가 다쳤어요",
                                        background_tasks=followup)
        save(ports, event, claim, result, inputs)

    with monkeypatch.context() as patch:
        patch.setattr(dispatch, "_save", add_message_then_save)
        anyio.run(tasks)
    assert not cards_of(seeded_db, rid)
    with seeded_db.connect() as conn:
        old, new = commands.messages(conn, seed.ORG, rid)
        assert old["id"] < new["id"]
        assert not conn.scalar(text("SELECT 1 FROM agent_reviews WHERE incident_id=:id"), dict(id=rid))
        assert [(d["input_version"], d["status"]) for d in dispatches(conn, rid) if d["seq"]] == [(old["id"], "done")]
    anyio.run(followup)
    report, = cards_of(seeded_db, rid)
    assert report["kind"] == "director_report"
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT input_version FROM agent_reviews WHERE card_id=:id"),
                           dict(id=report["id"])) == new["id"]
