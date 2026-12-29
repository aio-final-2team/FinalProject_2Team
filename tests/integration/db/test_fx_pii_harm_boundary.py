"""[TEST] A 위해 승격과 legacy의 기존 위해 분류를 보존해요."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import users
from app.mock import seed
from app.modules.documents import reply_service as reply
from app.modules.requests import agent_stub, commands, graph_agent
from tests.integration.db.test_a_reply import run
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_request_tools_db import sent_inquiry
from tests.integration.db.test_requests import rows

BODY = "[TEST] 아이 몸에 멍이 여러 개 있는데 설명 부탁드립니다."
HARM = "아이 몸에 멍이 여러 개 있는데"


class Model:
    def json(self, system, user):
        return dict(risk_level="uncertain", risk_category="child_safety", urgency="normal", intent="ask",
                    harm_quote=HARM)


@pytest.mark.parametrize("path", ["a", "legacy", "collaboration"])
def test_explicit_harm_stops_only_a_workers(seeded_db, monkeypatch, path):
    calls = []
    monkeypatch.setattr(reply, "draft_answer", lambda *args: calls.append(args))
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda _: Model())
    monkeypatch.setattr(agent_stub, "prefetch_public", lambda *a, **kw: {})
    monkeypatch.setattr(agent_stub, "draft_outside_lock", lambda req, fields, _: calls.append(fields)
                        if fields["risk_level"] != "urgent" else None)
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=BODY, client_request_id=str(uuid4()), trace_id="[TEST]",
                                 design="a" if path == "a" else "legacy")
    if path == "a":
        result, = run(seeded_db, req["id"], Model())
        assert not result.cards and [r.needed for r in result.reports] == ["human"]
    elif path == "legacy":
        agent_stub.run_request(req["id"])
        assert len([c for c in rows(seeded_db, "cards", req["id"]) if c["kind"] == "director_report"]) == 1
    else:
        monkeypatch.setenv("REQUEST_COLLAB_GRAPH", "1")
        monkeypatch.setattr(graph_agent, "_search_request", lambda *args: calls.append(args))
        monkeypatch.setattr(graph_agent, "_load_request_memory", lambda *args: calls.append(args))
        graph_agent.run_request(req["id"])
    saved = rows(seeded_db, "requests", req["id"])[0]
    assert (saved["risk_level"], saved["risk_category"], saved["status"]) == (
        "urgent" if path == "a" else "uncertain", "child_safety", "escalated")
    assert len(calls) == (0 if path == "a" else 1 if path == "legacy" else 2)
    assert saved["body"] == BODY
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:rid AND sender_type='agent'"),
                           dict(rid=req["id"])) == 0


def test_legacy_followup_preserves_develop_uncertain_classification(db_client, seeded_db, monkeypatch):
    card, _ = sent_inquiry(db_client, seeded_db, monkeypatch)
    seen = []

    class Followup(Model):
        def json(self, system, user):
            assert seeded_db.pool.checkedout() == 0
            seen.append(json.loads(user)["body"])
            return super().json(system, user)

    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda _: Followup())
    monkeypatch.setenv("ANSWER_WRITER", "stub")
    response = db_client.post(f"{BASE}/requests/{card['request_id']}/messages", headers=auth(seed.PARENT),
                              json={"body": BODY})
    assert response.status_code == 201, response.text
    req = rows(seeded_db, "requests", card["request_id"])[0]
    assert (req["risk_level"], req["status"]) == ("uncertain", "escalated")
    assert len(seen) == 1 and BODY in seen[0]


def test_a_followup_checks_full_dialogue_before_any_worker(seeded_db, monkeypatch):
    from types import SimpleNamespace

    from app.modules.orchestration.interfaces import CardDraft, RoleResult

    monkeypatch.setattr(reply, "draft_answer", lambda event, item, sources: RoleResult(item, cards=(
        CardDraft("reply_draft", "inquiry", dict(text="[TEST] 이전 초안", evidence=[])),)))
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body="[TEST] 준비물은요?", client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
    run(seeded_db, req["id"], SimpleNamespace(json=lambda *_: dict(risk_level="normal", intent="ask")))
    with seeded_db.begin() as conn:
        req = commands.get_request(conn, seed.ORG, req["id"], lock=True)
        commands.set_status(conn, req, "approved", action="approved", actor_type="user", actor_id=seed.TEACHER)
        commands.append_message(conn, seed.ORG, req["id"], seed.TEACHER, "[TEST] 지난 회신")
        commands.set_status(conn, req, "sent_or_booked", action="sent", actor_type="user", actor_id=seed.TEACHER)
        commands.append_message(conn, seed.ORG, req["id"], seed.PARENT, BODY)
    calls = []
    monkeypatch.setattr(reply, "draft_answer", lambda *args: calls.append(args))
    result, = run(seeded_db, req["id"], Model())
    assert not result.cards and [r.needed for r in result.reports] == ["human"] and calls == []
    saved = rows(seeded_db, "requests", req["id"])[0]
    assert (saved["risk_level"], saved["status"]) == ("urgent", "escalated")


@pytest.mark.parametrize("answer,urgent", [(False, False), (True, True), (None, True), (TimeoutError("[TEST]"), True)])
def test_urgent_recheck_reaches_the_right_cards_notifications_and_report(seeded_db, monkeypatch, answer, urgent):
    from app.modules.orchestration.interfaces import CardDraft, RoleResult
    from tests.integration.db.test_a_reply import run_all, start
    body = "[TEST] 다쳤을 때 바를 연고는 원에 있나요?"
    calls = []
    class Recheck:
        def json(self, system, user):
            data = json.loads(user)
            calls.append(data)
            if "lines" in data:
                if isinstance(answer, Exception):
                    raise answer
                return {"yes": answer}
            return dict(risk_level="urgent", risk_category="child_safety", urgency="urgent", intent="ask",
                        child_info=None, out_of_scope_kind=None,
                        items=[dict(work_type="inquiry", quote=body, risk_level="urgent", urgency="urgent",
                                    risk_category="child_safety", child_info=None)])
    monkeypatch.setattr(reply, "draft_answer", lambda event, item, sources: RoleResult(item, cards=(
        CardDraft("reply_draft", "inquiry", dict(text="[TEST] 연고 안내를 확인해 드릴게요.", evidence=[])),)))
    with seeded_db.begin() as conn:
        rid = start(conn, "inquiry", body)
    run_all(seeded_db, rid, Recheck())
    assert len([call for call in calls if "lines" in call]) == 1
    saved = rows(seeded_db, "requests", rid)[0]
    expected = ("urgent", "escalated") if urgent else ("normal", "awaiting_review")
    assert (saved["risk_level"], saved["status"]) == expected
    cards = rows(seeded_db, "cards", rid)
    assert sum(c["kind"] == "director_report" for c in cards) == int(urgent)
    assert sum(c["kind"] == "reply_draft" for c in cards) == int(not urgent)
    notifications = rows(seeded_db, "notifications", rid)
    assert any(n["kind"] == "urgent_complaint" for n in notifications) == urgent
    assert any(n["kind"] == "new_card" for n in notifications) == (not urgent)
    assert saved["body"] == body
