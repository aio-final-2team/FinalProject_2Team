"""[TEST] 연결 판의 실제 legacy/A 회신 저장과 승인·보류에 자리표가 남지 않아요."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json

from agents.graphs import answer as writing
from app.core import users
from app.core.pii_fields import pii_text, write_row
from app.mock import seed
from app.modules.documents import answer, reply_service as reply
from app.modules.orchestration.interfaces import Incident, WorkItem
from app.modules.requests import agent_stub, commands, graph_agent, supervisor
from tests.integration.db.test_a_reply import run, start
from tests.integration.db.test_a_sources import EVENT, PARENT, upload
from tests.integration.db.test_cards import BASE, auth


@pytest.mark.parametrize("design,damage", [
    (design, damage) for design in ("legacy", "a") for damage in (None, "truncate", "anonymous")
] + [("collaboration", None), ("collaboration_prefix", None)])
def test_reply_restores_before_validation_and_approval_or_holds(db_client, seeded_db, monkeypatch, design, damage):
    content = f"[TEST] {EVENT}에서 노을과 바다가 블록 놀이를 했어요."
    prefix = design == "collaboration_prefix"
    if prefix:
        with seeded_db.begin() as conn:
            for child, name in ((seed.CHILD, "가온이"), (seed.CHILD_OTHER, "가온")):
                conn.execute(text("UPDATE children SET display_name=:display_name WHERE id=:id"),
                             write_row(dict(id=child, display_name=name), "children"))
        content = f"[TEST] {EVENT}에서 가온이가 가온과 블록 놀이를 했어요."
    upload(content)
    seen = []

    class Model:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            data = json.loads(user)
            seen.append((self.role, data))
            if prefix and data.get("chunks"):
                assert "가온이가" in data["chunks"][0]["content"]
                assert "가온과" not in str(data)
            if self.role == "SUPERVISOR":
                return dict(risk_level="normal", intent="ask", out_of_scope_kind=None)
            if self.role == "CHECKER":
                return dict(passed=True, issues=[])
            source = data["chunks"][0]
            value = source["content"]
            if damage == "truncate":
                value = value.replace("⟫", "")
            elif damage == "anonymous":
                value = "○○와 놀았어요."
            return dict(text=value, evidence=[dict(chunk_id=source["chunk_id"], quote=source["content"])])

    monkeypatch.setenv("ANSWER_GATHER", "fixed")
    monkeypatch.setenv("ANSWER_WRITER", "graph")
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(writing, "OpenAIModel", Model)
    monkeypatch.setattr(supervisor, "OpenAIModel", Model)
    monkeypatch.setattr(reply._Model, "json", lambda self, system, user: Model(self.role).json(system, user))
    monkeypatch.setattr(answer, "references", lambda req, **_: {})
    monkeypatch.setattr(agent_stub, "prefetch_public", lambda *a, **kw: {})
    with seeded_db.begin() as conn:
        if design == "a":
            rid = start(conn, body=f"[TEST] {EVENT} 활동은 어땠나요?")
        else:
            req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                body=f"[TEST] {EVENT} 활동은 어땠나요?", client_request_id=str(uuid4()), trace_id="[TEST]", design="legacy")
            rid = req["id"]
            sources = reply.documents(conn, seed.ORG, PARENT, "inquiry", "notice", EVENT) if design.startswith("collaboration") else []
    if design == "a":
        [result] = run(seeded_db, rid)
        assert [h.code for h in result.holds] == (["H3"] if damage else [])
    elif design.startswith("collaboration"):
        monkeypatch.setenv("REQUEST_COLLAB_GRAPH", "1")
        monkeypatch.setattr(graph_agent, "_search_request", lambda *_: sources)
        monkeypatch.setattr(graph_agent, "_load_request_memory", lambda *_: [])
        graph_agent.run_request(rid)
    else:
        agent_stub.run_request(rid)
    with seeded_db.connect() as conn:
        card = conn.execute(pii_json("SELECT * FROM cards WHERE request_id=:rid AND kind='reply_draft'", reads=('cards.draft', 'cards.check_result')),
                            dict(rid=rid)).mappings().one()
    assert all("노을" not in str(data) and "바다" not in str(data) for _, data in seen)
    assert all(marker not in str((card["draft"], card["check_result"])) for marker in ("⟪", "⟫", "아이:", "○○"))
    assert card["check_result"]["passed"] == (damage is None)
    if damage:
        assert not card["draft"].get("text")
        assert db_client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER), json=dict(
            version=card["version"], decision="approve")).status_code == 409
    else:
        assert card["draft"]["text"] == content
        with seeded_db.connect() as conn:
            assert conn.scalar(pii_text("SELECT quote FROM card_evidence WHERE card_id=:id", reads=('card_evidence.quote',)), dict(id=card["id"])) == content
        approved = db_client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER),
                                 json=dict(version=card["version"], decision="approve"))
        assert approved.status_code == 200, approved.text
    parent = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT))
    assert parent.status_code == 200
    with seeded_db.connect() as conn:
        outgoing = [m["body"] for m in commands.messages(conn, seed.ORG, rid) if m["sender_role"] == "teacher"]
    assert outgoing == ([] if damage else [content])
    assert all(marker not in str((outgoing, parent.json())) for marker in ("⟪", "⟫", "아이:", "○○"))


def test_related_questions_are_masked_at_actual_answer_model_boundary(seeded_db, monkeypatch):
    content = f"[TEST] {EVENT} 준비물은 물통이에요."
    related = "[TEST] 노을과 바다가 겨울방학에 먼저 물었어요."
    upload(content)
    with seeded_db.begin() as conn:
        rid = start(conn)
        version = commands.messages(conn, seed.ORG, rid)[-1]["id"]
        sources = reply.documents(conn, seed.ORG, PARENT, "inquiry", "notice", EVENT)
    seen = []

    def respond(self, system, user):
        data = json.loads(user)
        seen.append(data)
        assert "노을" not in system + user and "바다" not in system + user
        if self.role == "CHECKER":
            return dict(passed=True, issues=[])
        return dict(text=data["related_questions"][0], evidence=[dict(
            chunk_id=data["chunks"][0]["chunk_id"], quote=data["chunks"][0]["content"])])

    monkeypatch.setattr(reply._Model, "json", respond)
    monkeypatch.setattr(answer, "references", lambda req, **_: {})
    event = Incident(seed.ORG, rid, "request", rid, version, "inquiry", PARENT, "[TEST]")
    token = writing.related_questions.set((related,))
    try:
        result = reply.draft_answer(event, WorkItem(1, "inquiry"), sources)
    finally:
        writing.related_questions.reset(token)
    assert len(seen) == 2 and all(data["related_questions"][0].count("⟪아이") == 2 for data in seen)
    assert result.cards[0].payload["text"] == related
    assert result.cards[0].payload["check_result"]["passed"]
    assert all(marker not in str(result.cards[0].payload) for marker in ("⟪", "⟫", "○○"))
