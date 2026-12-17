"""[TEST] 연결 판의 실제 legacy/A 회신 저장과 승인·보류에 자리표가 남지 않아요."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents.graphs import answer as writing
from app.core import users
from app.mock import seed
from app.modules.documents import answer, reply_service as reply
from app.modules.requests import agent_stub, commands, graph_agent, supervisor
from tests.integration.db.test_a_reply import run, start
from tests.integration.db.test_a_sources import EVENT, PARENT, upload
from tests.integration.db.test_cards import BASE, auth


@pytest.mark.parametrize("design,damage", [
    (design, damage) for design in ("legacy", "a") for damage in (None, "truncate", "anonymous")
] + [("collaboration", None)])
def test_reply_restores_before_validation_and_approval_or_holds(db_client, seeded_db, monkeypatch, design, damage):
    content = f"[TEST] {EVENT}에서 노을과 바다가 블록 놀이를 했어요."
    upload(content)
    seen = []

    class Model:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            data = json.loads(user)
            seen.append((self.role, data))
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
    monkeypatch.setattr(answer, "references", lambda _: {})
    monkeypatch.setattr(agent_stub, "prefetch_public", lambda *a, **kw: {})
    with seeded_db.begin() as conn:
        if design == "a":
            rid = start(conn, body=f"[TEST] {EVENT} 활동은 어땠나요?")
        else:
            req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                body=f"[TEST] {EVENT} 활동은 어땠나요?", client_request_id=str(uuid4()), trace_id="[TEST]", design="legacy")
            rid = req["id"]
            sources = reply.documents(conn, seed.ORG, PARENT, "inquiry", "notice", EVENT) if design == "collaboration" else []
    if design == "a":
        [result] = run(seeded_db, rid)
        assert [h.code for h in result.holds] == (["H3"] if damage else [])
    elif design == "collaboration":
        monkeypatch.setenv("REQUEST_COLLAB_GRAPH", "1")
        monkeypatch.setattr(graph_agent, "_search_request", lambda *_: sources)
        monkeypatch.setattr(graph_agent, "_load_request_memory", lambda *_: [])
        graph_agent.run_request(rid)
    else:
        agent_stub.run_request(rid)
    with seeded_db.connect() as conn:
        card = conn.execute(text("SELECT * FROM cards WHERE request_id=:rid AND kind='reply_draft'"),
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
            assert conn.scalar(text("SELECT quote FROM card_evidence WHERE card_id=:id"), dict(id=card["id"])) == content
        approved = db_client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER),
                                 json=dict(version=card["version"], decision="approve"))
        assert approved.status_code == 200, approved.text
    parent = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT))
    assert parent.status_code == 200
    with seeded_db.connect() as conn:
        outgoing = [m["body"] for m in commands.messages(conn, seed.ORG, rid) if m["sender_role"] == "teacher"]
    assert outgoing == ([] if damage else [content])
    assert all(marker not in str((outgoing, parent.json())) for marker in ("⟪", "⟫", "아이:", "○○"))
