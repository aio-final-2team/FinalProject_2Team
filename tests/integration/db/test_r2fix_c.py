"""[TEST] legacy 요청의 지연 회신, 문서 검색, 누락 복구와 그래프 승인 대기."""

from db.seeds.pii import seed_event_query
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Event

import pytest
from sqlalchemy import text

from app.core import config
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import search
from app.modules.requests import agent_stub, graph_agent, runner
from tests.integration.db import test_request_collaboration_complaint as complaint
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_request_lock_timeout import cards_of, handoff_reasons, queued, use_model


@pytest.fixture(autouse=True)
def legacy(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    monkeypatch.delenv("REQUEST_COLLAB_GRAPH", raising=False)


def late_reply(db, monkeypatch, run):
    entered, release = Event(), Event()

    def hold(role):
        if role == "DOCUMENT":
            entered.set()
            assert release.wait(15)

    use_model(db, monkeypatch, hold)
    rid, _ = queued()
    future = runner.start(run, rid)
    try:
        assert entered.wait(10)
        monkeypatch.setattr(runner, "_start_agent", lambda _: future)
        monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 0)
        runner.run_request(rid)
        assert handoff_reasons(db, rid) == ["ai_timeout"]
        card, = cards_of(db, rid)
        assert not card["draft"].get("text")
    finally:
        release.set()
        result = future.result(timeout=15)
    late, = cards_of(db, rid)
    assert (late["id"], late["version"], late["draft"]["text"]) == (card["id"], 2, "[TEST] 자료 확인 답")
    return rid, late, result


def test_late_reply_has_one_document_event(db_client, seeded_db, monkeypatch):
    rid, card, _ = late_reply(seeded_db, monkeypatch, agent_stub.run_request)
    with seeded_db.connect() as conn:
        events = conn.execute(seed_event_query(conn, """
            SELECT card_id,agent_name,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id AND action='drafted' ORDER BY id
        """), dict(id=rid)).all()
    assert [(cid, name, detail.get("late")) for cid, name, detail in events] == [(card["id"], "document", True)]
    stream = db_client.get(f"{BASE}/requests/{rid}/stream", headers=auth(seed.PARENT))
    assert stream.status_code == 200 and stream.text.count('"stage": "drafting"') == 1


def test_collaboration_retries_notice_once(seeded_db, monkeypatch):
    complaint.setup(seeded_db, monkeypatch)
    rid, _ = queued(complaint.BODY, "complaint")
    calls = []
    original = search.search_documents

    def transient(user, org, kind, *args, **kwargs):
        calls.append(kind)
        if calls == ["notice"]:
            raise TimeoutError("[TEST] 첫 공지 검색 지연")
        return original(user, org, kind, *args, **kwargs)

    monkeypatch.setattr(search, "search_documents", transient)
    graph_agent.run_request(rid)
    assert calls == ["notice", "notice", "policy"]
    card, = cards_of(seeded_db, rid)
    assert card["draft"]["text"] == "[TEST] 행정실 안내를 확인해 주세요."


def test_missing_card_requeued_at_sweep_time(seeded_db, monkeypatch):
    rid, _ = queued()
    now = datetime.now(KST) + timedelta(minutes=6)
    sent = []
    monkeypatch.setattr(runner, "run_request", sent.append)
    runner.sweep_missing_cards(now)
    assert sent.count(rid) == 1
    with seeded_db.connect() as conn:
        event = conn.execute(seed_event_query(conn, """
            SELECT created_at,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id AND action='agent_requeued'
        """), dict(id=rid)).one()
    assert tuple(event) == (now, {})
    runner.sweep_missing_cards(now + timedelta(minutes=5))
    assert handoff_reasons(seeded_db, rid) == ["card_missing"]


def test_late_graph_waits_for_handoff_card(seeded_db, monkeypatch):
    rid, card, result = late_reply(seeded_db, monkeypatch, graph_agent.run_request)
    assert card["graph_thread_id"] == graph_agent.thread_id(rid)
    assert result["card_id"] == str(card["id"])
    assert result["__interrupt__"][0].value == {"card_id": str(card["id"])}


def test_legacy_complaint_keeps_graph_after_switch(seeded_db, monkeypatch):
    complaint.setup(seeded_db, monkeypatch)
    rid, _ = queued(complaint.BODY, "complaint")
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    runner.run_request(rid)
    card, = cards_of(seeded_db, rid)
    assert card["draft"]["text"] == "[TEST] 행정실 안내를 확인해 주세요."
    assert complaint.FakeModel.calls == ["DOCUMENT", "CHECKER"]
    assert card["graph_thread_id"] == graph_agent.thread_id(rid)
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE incident_id=:id"), dict(id=rid))
