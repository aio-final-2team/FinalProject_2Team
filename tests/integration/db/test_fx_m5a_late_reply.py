"""[TEST] 실제 접수·시간 초과·늦은 모델 완료 뒤 같은 빈 카드만 채운다."""

from dataclasses import replace
from datetime import datetime, timedelta
from threading import Event
from types import SimpleNamespace

import anyio
import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core.pii_fields import pii_text

from app.core import config, jobs
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import reply_service
from app.modules.orchestration import entry, store
from app.modules.requests import agent_stub, commands, runner
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_reply import QUESTION, QUOTE, model
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_request_lock_timeout import cards_of, queued, request_snapshot, use_model


@pytest.fixture
def delayed(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 2)
    upload(f"{EVENT} {QUOTE}")
    entered, release, settled = Event(), Event(), Event()
    futures = []
    start = runner.start

    def track(call, *args):
        future = start(call, *args)
        if call is reply_service.draft_answer:
            futures.append(future)
        return future

    def write(data):
        entered.set()
        assert release.wait(30), "[TEST] 늦은 모델 해제"
        chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
        return dict(text="[TEST] 물통을 준비해 주세요.",
                    evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])

    model(monkeypatch, write)
    monkeypatch.setattr(runner, "start", track)

    def finish():
        assert futures
        # 운영 콜백 뒤에 붙여 DB 커밋까지 기다린다.
        completed = set()

        def done(future):
            completed.add(future)
            if len(completed) == len(futures):
                settled.set()

        settled.clear()
        for future in futures:
            future.add_done_callback(done)
        release.set()
        assert settled.wait(30), "[TEST] 늦은 저장 완료"

    yield SimpleNamespace(entered=entered, release=release, finish=finish, futures=futures)
    if futures:
        finish()


@pytest.mark.parametrize("kind", ["inquiry", "complaint"])
def test_timeout_fills_same_card_without_sending(db_client, seeded_db, delayed, kind):
    rid, tasks = queued(QUESTION, kind)
    anyio.run(tasks)
    assert delayed.entered.is_set()
    before, = cards_of(seeded_db, rid)
    assert not before["draft"].get("text") and before["version"] == 1
    delayed.finish()
    after, = cards_of(seeded_db, rid)
    assert after["draft"].get("text") == "[TEST] 물통을 준비해 주세요."
    assert (after["id"], after["status"], after["version"]) == (before["id"], "pending", 2)
    assert after["check_result"]["passed"]
    with seeded_db.connect() as conn:
        assert conn.scalar(pii_text("SELECT quote FROM card_evidence WHERE card_id=:id", reads=('card_evidence.quote',)), dict(id=after["id"])) == QUOTE
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "awaiting_review"
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id"), dict(id=rid)) == 1
        assert conn.scalars(text("SELECT status FROM agent_dispatch WHERE incident_id=:id AND seq IS NOT NULL"),
                            dict(id=rid)).all() == ["failed"]
    # 같은 접수 재전달로 초안·검토·발송이 늘지 않는다.
    runner.run_request(rid)
    assert cards_of(seeded_db, rid) == [after]
    response = decide(db_client, after["id"], version=2)
    assert response.status_code == 200, response.text
    assert response.json()["request"]["status"] == "sent_or_booked"


@pytest.mark.parametrize("change", ["edit_approve", "reject", "hold", "new_input", "reclaim", "urgent", "notice",
                                    "remove_timeout", "wrong_timeout", "inactive_teacher"])
def test_late_reply_preserves_changed_target(db_client, seeded_db, delayed, change):
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    assert delayed.entered.is_set()
    card, = cards_of(seeded_db, rid)
    if change in ("edit_approve", "reject", "hold"):
        extra = {"edit_approve": {"edited_content": {"text": "[TEST] 담임 답변"}},
                 "reject": {"reason_code": "wrong_fact"},
                 "hold": {"reason_text": "[TEST] 확인 중",
                          "hold_until": (datetime.now(KST).date() + timedelta(days=1)).isoformat()}}[change]
        response = decide(db_client, card["id"], change, **extra)
        assert response.status_code == 200, response.text
    else:
        with seeded_db.begin() as conn:
            if change == "new_input":
                commands.append_message(conn, seed.ORG, rid, seed.PARENT, "[TEST] 출발 시각도 알려 주세요")
            elif change == "reclaim":
                key = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id AND seq IS NOT NULL"),
                                  dict(id=rid))
                assert store.reopen_dispatch(conn, seed.ORG, key)
            elif change == "urgent":
                commands.reclassify_risk(conn, seed.ORG, rid, "urgent", "child_safety")
            elif change == "notice":
                conn.execute(text("UPDATE requests SET intent='notice' WHERE id=:id"), dict(id=rid))
            elif change == "remove_timeout":
                conn.execute(text("DELETE FROM events WHERE request_id=:id AND detail->>'handoff_reason'='ai_timeout'"),
                             dict(id=rid))
            elif change == "wrong_timeout":
                from db.seeds.pii import fixture_event_rows
                from app.core.pii_fields import event_params
                for event in fixture_event_rows(conn, "request_id=:id AND detail->>'handoff_reason'='ai_timeout'", dict(id=rid)):
                    conn.execute(text("UPDATE events SET detail=CAST(:detail AS jsonb),secure_detail=:secure_detail WHERE id=:id"),
                                 event_params(dict(id=event['id'], detail=dict(event['detail'], dispatch_id='other'))))
            else:
                conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.TEACHER))
    before = request_snapshot(seeded_db, rid)
    delayed.finish()
    assert request_snapshot(seeded_db, rid) == before


def test_late_completion_before_handoff_commit(seeded_db, delayed, monkeypatch):
    manual = entry._manual

    def finish_before_save(item, problem):
        delayed.release.set()
        assert delayed.futures[0].result(timeout=20).cards
        return manual(item, problem)

    monkeypatch.setattr(entry, "_manual", finish_before_save)
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    delayed.finish()
    card, = cards_of(seeded_db, rid)
    assert card["draft"]["text"] == "[TEST] 물통을 준비해 주세요."
    assert card["version"] == 2


@pytest.mark.parametrize("failure", ["evidence_changed", "exception"])
def test_late_verification_failure_keeps_empty_card(seeded_db, delayed, monkeypatch, caplog, failure):
    original = reply_service.draft_answer

    def changed(*args):
        result = original(*args)
        if failure == "exception":
            raise RuntimeError("[TEST] private@example.org")
        with seeded_db.begin() as conn:
            conn.execute(pii_json('UPDATE document_chunks SET content=:_pii_content WHERE id=:id', writes={'_pii_content': 'document_chunks.content'}, defaults={'_pii_content': '[TEST] 다른 원문'}),
                         dict(id=result.cards[0].payload["evidence"][0]["chunk_id"]))
        return result

    monkeypatch.setattr(reply_service, "draft_answer", changed)
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    before = request_snapshot(seeded_db, rid)
    delayed.finish()
    assert request_snapshot(seeded_db, rid) == before
    assert "A 늦은 초안 저장 생략" in caplog.text
    assert "private@example.org" not in caplog.text


def test_two_late_items_fill_their_own_cards(seeded_db, delayed):
    rid, tasks = queued(f"[TEST] {EVENT} 준비물? {EVENT} 준비물?")
    anyio.run(tasks)
    before = cards_of(seeded_db, rid)
    assert len(before) == 2 and all(not c["draft"].get("text") for c in before)
    delayed.finish()
    after = cards_of(seeded_db, rid)
    assert [c["id"] for c in after] == [c["id"] for c in before]
    assert all(c["version"] == 2 and c["draft"]["text"] == "[TEST] 물통을 준비해 주세요." for c in after)


def test_legacy_late_reply_survives_design_switch(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    entered, release = Event(), Event()

    def hold(role):
        if role == "DOCUMENT":
            entered.set()
            assert release.wait(30)

    use_model(seeded_db, monkeypatch, hold)
    rid, _ = queued()
    future = runner.start(agent_stub.run_request, rid)
    try:
        assert entered.wait(20)
        monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
        monkeypatch.setattr(runner, "_start_agent", lambda _: future)
        monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 0)
        runner.run_request(rid)
        card, = cards_of(seeded_db, rid)
        assert not card["draft"].get("text")
    finally:
        release.set()
        future.result(timeout=30)
    late, = cards_of(seeded_db, rid)
    assert (late["id"], late["version"], late["draft"]["text"]) == (card["id"], 2, "[TEST] 자료 확인 답")
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT 1 FROM agent_dispatch WHERE incident_id=:id"), dict(id=rid))
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id"), dict(id=rid)) == 1


def test_reject_between_handoff_commit_and_callback_registration(db_client, seeded_db, delayed, monkeypatch):
    watch = entry._Run.watch_late
    responses = []

    def reject_before_watch(run, item, future):
        card, = cards_of(seeded_db, run.event.source_id)
        response = decide(db_client, card["id"], "reject", reason_code="wrong_fact")
        responses.append(response.status_code)
        return watch(run, item, future)

    monkeypatch.setattr(entry._Run, "watch_late", reject_before_watch)
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    assert responses == [200]
    before = request_snapshot(seeded_db, rid)
    delayed.finish()
    assert request_snapshot(seeded_db, rid) == before
