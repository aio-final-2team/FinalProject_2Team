"""[TEST] 실제 실행 경로의 실패 배정과 사람 인계, legacy 응답을 확인한다."""

from concurrent.futures import Future
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Event

import anyio
import pytest
from sqlalchemy import text

from agents.graphs import dispatch
from app.core import config, jobs
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import reply_service
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import CardDraft, Claim, Hold, HoldCode, RoleResult, WorkItem
from app.modules.requests import runner
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_request_lock_timeout import cards_of, handoff_reasons, queued


@pytest.fixture(autouse=True)
def runtime(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)

    def reply(event, item, sources):
        return RoleResult(item, (CardDraft("reply_draft", "inquiry", {"text": f"[TEST] 답 {item.seq}"}),))

    monkeypatch.setattr(reply_service, "draft_answer", reply)


def items(db, rid):
    with db.connect() as conn:
        return conn.execute(text("""
            SELECT id,seq,status,lease_until,attempt FROM agent_dispatch
            WHERE incident_id=:id AND seq IS NOT NULL ORDER BY seq
        """), dict(id=rid)).mappings().all()


def assert_failed(db, rid, seq, reason):
    row = next(row for row in items(db, rid) if row["seq"] == seq)
    assert row["status"] == "failed"
    assert row["lease_until"] is None
    assert handoff_reasons(db, rid) == [reason]
    with db.connect() as conn:
        assert conn.scalar(text("""
            SELECT count(*) FROM events WHERE request_id=:id AND action='checked'
            AND detail->>'dispatch_id'=:key AND detail->>'dispatch_status'='failed'
        """), dict(id=rid, key=str(row["id"]))) == 1
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id"), dict(id=rid)) == 1
        assert not conn.scalar(text("""
            SELECT 1 FROM events WHERE request_id=:id AND action IN ('approved','sent')
        """), dict(id=rid))
    return row


def test_unhandled_item_error_preserves_completed_sibling(db_client, seeded_db, monkeypatch):
    save = dispatch._save

    def fail_second(ports, event, claim, result, inputs):
        if result.item.seq == 2:
            raise RuntimeError("[TEST] 저장 장애 private@example.org")
        return save(ports, event, claim, result, inputs)

    monkeypatch.setattr(dispatch, "_save", fail_second)
    rid, tasks = queued("[TEST] 식단? 준비물?")
    anyio.run(tasks)
    assert_failed(seeded_db, rid, 2, "ai_failed")
    assert [(r["seq"], r["status"]) for r in items(seeded_db, rid)] == [(1, "done"), (2, "failed")]
    cards = cards_of(seeded_db, rid)
    assert {c["draft"].get("text") for c in cards} == {"[TEST] 답 1", None}
    assert all(c["status"] == "pending" for c in cards)
    items_before = items(seeded_db, rid)
    runner.run_request(rid)
    assert items(seeded_db, rid) == items_before
    assert [c["id"] for c in cards_of(seeded_db, rid)] == [c["id"] for c in cards]
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("""
            SELECT 1 FROM events WHERE request_id=:id AND detail::text LIKE '%private@example.org%'
        """), dict(id=rid))
    manual, = [c for c in cards if not c["draft"].get("text")]
    assert decide(db_client, manual["id"]).status_code == 409
    response = decide(db_client, manual["id"], "edit_approve", edited_content={"text": "[TEST] 담임 답변"})
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("slow_seq", [1, 2])
def test_reply_timeout_records_only_failed_item(db_client, seeded_db, monkeypatch, slow_seq):
    entered, release, finished = Event(), Event(), Event()
    reply = reply_service.draft_answer

    def slow(*args):
        if args[1].seq != slow_seq:
            return reply(*args)
        entered.set()
        try:
            assert release.wait(10)
            return reply(*args)
        finally:
            finished.set()

    monkeypatch.setattr(reply_service, "draft_answer", slow)
    monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 1)  # 서버가 느려도 옆 질문은 끝낼 만큼 둔다
    rid, tasks = queued("[TEST] 식단? 준비물?")
    try:
        anyio.run(tasks)
        assert entered.is_set()
        assert_failed(seeded_db, rid, slow_seq, "ai_timeout")
        assert [(r["seq"], r["status"]) for r in items(seeded_db, rid)] == [
            (seq, "failed" if seq == slow_seq else "done") for seq in (1, 2)]
        assert {c["draft"].get("text") for c in cards_of(seeded_db, rid)} == {None, f"[TEST] 답 {3 - slow_seq}"}
        manual, = [c for c in cards_of(seeded_db, rid) if not c["draft"].get("text")]
        response = decide(db_client, manual["id"], "edit_approve", edited_content={"text": "[TEST] 담임 답변"})
        assert response.status_code == 200, response.text
    finally:
        release.set()
        assert finished.wait(10)


def test_whole_run_timeout_records_failed_handoff(seeded_db, monkeypatch):
    entered, release, finished = Event(), Event(), Event()

    def blocked(*args, **kwargs):
        entered.set()
        try:
            assert release.wait(10)
        finally:
            finished.set()

    monkeypatch.setattr(entry, "dispatch", blocked)
    monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 0.2)
    rid, tasks = queued("[TEST] 준비물?")
    try:
        anyio.run(tasks)
        assert entered.is_set()
        assert_failed(seeded_db, rid, 1, "ai_timeout")
        card, = cards_of(seeded_db, rid)
        assert card["kind"] == "reply_draft" and not card["draft"].get("text")
    finally:
        release.set()
        assert finished.wait(10)


@pytest.mark.parametrize("body,status", [("[TEST] 아이가 다쳤어요", "escalated"),
                                        ("[TEST] 준비물?", "done")])
def test_missing_card_handoff_is_not_execution_failure(seeded_db, body, status):
    rid, _ = queued(body)
    with seeded_db.connect() as conn:
        root = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id AND seq IS NULL"), dict(id=rid))
    entry.run_dispatch(root, handoff=True)
    assert [r["status"] for r in items(seeded_db, rid)] == [status]


@pytest.mark.parametrize("reason", ["ai_failed", "ai_timeout"])
def test_legacy_started_request_preserves_develop_handoff(seeded_db, monkeypatch, reason):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    rid, _ = queued("[TEST] 준비물?")
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    future = Future()
    if reason == "ai_failed":
        future.set_exception(RuntimeError("[TEST] private@example.org"))
    monkeypatch.setattr(runner, "_start_agent", lambda _: future)
    monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 0)
    runner.run_request(rid)
    card, = cards_of(seeded_db, rid)
    assert (card["kind"], card["status"], card["assignee_id"]) == ("reply_draft", "pending", seed.TEACHER)
    assert not card["draft"].get("text")
    assert card["check_result"] == dict(passed=False, attempt=0,
                                        issues=[dict(field="출처", problem=runner.HANDOFF_FACTS[reason])])
    assert handoff_reasons(seeded_db, rid) == [reason] * (2 if reason == "ai_failed" else 1)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "awaiting_review"
        assert not conn.scalar(text("SELECT 1 FROM agent_dispatch WHERE incident_id=:id"), dict(id=rid))


def test_failed_dispatch_keeps_claim_and_hold_checks(db_client, seeded_db):
    rid, (cid,), (key,) = prepare(seeded_db)
    with seeded_db.begin() as conn:
        assert store.reopen_dispatch(conn, seed.ORG, key)
    assert decide(db_client, cid).status_code == 409
    with seeded_db.begin() as conn:
        claim = store.claim(conn, seed.ORG, key, datetime.now(KST) + timedelta(minutes=1))
        result = RoleResult(WorkItem(0, "inquiry"))
        with pytest.raises(ValueError, match="선점"):
            store.fail(conn, seed.ORG, Claim(key, claim.attempt - 1), result)
        with pytest.raises(ValueError, match="결과"):
            store.fail(conn, seed.ORG, claim, RoleResult(WorkItem(9, "inquiry")))
        hold = store.add_hold(conn, seed.ORG, key, Hold(HoldCode.ANSWER_GAP, "[TEST] 근거 확인"))
        store.fail(conn, seed.ORG, claim, result)
        assert store.get_dispatch(conn, seed.ORG, key)["status"] == "failed"
        with pytest.raises(ValueError, match="선점"):
            store.complete(conn, seed.ORG, claim, result)
    assert decide(db_client, cid).status_code == 409
    with seeded_db.begin() as conn:
        store.release_hold(conn, seed.ORG, hold, seed.TEACHER)
        assert store.get_dispatch(conn, seed.ORG, key)["status"] == "failed"
    assert decide(db_client, cid).status_code == 200
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "sent_or_booked"
