"""[TEST] 실제 감독·legacy 답변 호출부가 요청 범위의 이름을 가리는지 확인해요."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents.graphs import answer as writing
from app.core import users
from app.core.pii_fields import write_row
from app.mock import seed
from app.modules.documents import answer
from app.modules.orchestration import entry
from app.modules.requests import agent_stub, commands, graph_agent, supervisor
from tests.integration.db.test_a_reply import run
from tests.integration.db.test_a_sources import EVENT, upload

BODY = f"[TEST] 하늘이가 노을과 긴바다에게 알릴 {EVENT} 준비물은 뭔가요?"
QUOTE = "준비물은 물통"


def intake(engine, design, body=BODY):
    with engine.begin() as conn:
        conn.execute(text("UPDATE children SET display_name=:display_name WHERE id=:id"),
                     write_row(dict(id=seed.CHILD_OTHER, display_name="긴바다"), "children"))
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=body, client_request_id=str(uuid4()), trace_id="[TEST]", design=design)
    return req


def assert_private(calls):
    assert calls, "[TEST] 모델이 실제로 호출돼야 해요"
    for _, system, data in calls:
        assert "노을" not in system + str(data) and "긴바다" not in system + str(data), calls
        if "question" in data or "body" in data:
            assert "하늘" in data.get("question", data.get("body", ""))


@pytest.mark.parametrize("path", ["a", "legacy", "collaboration"])
def test_scoped_supervisor_keeps_names_local(seeded_db, monkeypatch, path):
    calls = []

    class Model:
        def json(self, system, user):
            calls.append(("SUPERVISOR", system, json.loads(user)))
            return dict(intent="notice", out_of_scope_kind=None, risk_level="normal", topic_key="belongings")

    req = intake(seeded_db, "a" if path == "a" else "legacy")
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(supervisor, "OpenAIModel", lambda _: Model())
    monkeypatch.setattr(entry, "OpenAIModel", lambda _: Model())
    monkeypatch.setattr(agent_stub, "prefetch_public", lambda *a, **kw: {})
    if path == "a":
        run(seeded_db, req["id"], Model())
    elif path == "legacy":
        agent_stub.run_request(req["id"])
    else:
        assert graph_agent._high_risk_request(req["id"])["risk_level"] == "normal"
    assert_private(calls)
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, req["id"])["body"] == BODY


def test_a_names_do_not_break_two_original_question_spans(seeded_db, monkeypatch):
    first = "[TEST] 노을이가 물은 출발 시간은?"
    second = " 하늘이가 긴바다에게 알릴 준비물은?"
    req = intake(seeded_db, "a", first + second)
    calls = []

    class Model:
        def json(self, system, user):
            data = json.loads(user)
            calls.append(("SUPERVISOR", system, data))
            one, two, _ = data["body"].split("?")
            fields = dict(intent="notice", risk_level="normal", out_of_scope_kind=None)
            return dict(fields, items=[dict(fields, work_type="inquiry", quote=q) for q in (one + "?", two + "?")])

    results = run(seeded_db, req["id"], Model())
    assert [r.item.evidence_span for r in results] == [(0, len(first)), (len(first), len(first + second))]
    assert_private(calls)


@pytest.mark.parametrize("gather", ["fixed", "agent"])
def test_legacy_initial_and_followup_answer_inputs(db_client, seeded_db, monkeypatch, gather):
    from tests.integration.db.test_cards import BASE, auth

    upload(f"{EVENT} {QUOTE}. 노을과 긴바다에게 알려요.")
    req = intake(seeded_db, "legacy")
    seen = []

    class Model:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            data = json.loads(user)
            seen.append((self.role, system, data))
            if self.role == "SUPERVISOR":
                return dict(risk_level="normal", intent="ask", out_of_scope_kind=None, topic_key="belongings")
            if self.role == "GATHER":
                return dict(calls=[] if data["found"] else [dict(tool="documents", args=dict(doc_type="notice", query=EVENT))],
                            done=bool(data["found"]))
            if self.role == "CHECKER":
                passed = sum(role == "CHECKER" for role, *_ in seen) > 1
                return dict(passed=passed, issues=[] if passed else [dict(field="누락", problem="[TEST] 다시 확인해요")])
            source = next(c for c in data["chunks"] if QUOTE in c["content"])
            return dict(text="[TEST] 물통을 준비해 주세요.", evidence=[dict(chunk_id=source["chunk_id"], quote=QUOTE)])

    monkeypatch.setenv("ANSWER_GATHER", gather)
    monkeypatch.setenv("ANSWER_WRITER", "graph")
    monkeypatch.setattr(writing, "OpenAIModel", Model)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(supervisor, "OpenAIModel", Model)
    monkeypatch.setattr(agent_stub, "prefetch_public", lambda *a, **kw: {})
    monkeypatch.setattr(answer, "references", lambda _: dict(memories=[dict(content="노을과 긴바다에게 안내")],
                        prior_answer=dict(id="reference", answer="노을과 긴바다에게 전달")))
    cid = agent_stub.run_request(req["id"])
    assert_private(seen)
    assert {role for role, *_ in seen} >= {"DOCUMENT", "CHECKER"}
    assert sum(role == "DOCUMENT" for role, *_ in seen) == sum(role == "CHECKER" for role, *_ in seen) == 2
    response = db_client.post(f"{BASE}/cards/{cid}/decisions", headers=auth(seed.TEACHER), json={
        "version": 1, "decision": "edit_approve", "edited_content": {"text": "[TEST] 지난 회신"}})
    assert response.status_code == 200, response.text
    seen.clear()
    response = db_client.post(f"{BASE}/requests/{req['id']}/messages", headers=auth(seed.PARENT),
                              json={"body": BODY + " 다시 알려 주세요."})
    assert response.status_code == 201, response.text
    assert_private(seen)
    assert {role for role, *_ in seen} >= {"SUPERVISOR", "DOCUMENT", "CHECKER"}
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, req["id"])["body"] == BODY
        assert commands.messages(conn, seed.ORG, req["id"])[-1]["body"] == BODY + " 다시 알려 주세요."


def test_legacy_collaboration_writer_checker_and_gather(seeded_db, monkeypatch):
    upload(f"{EVENT} {QUOTE}. 노을과 긴바다에게 알려요.")
    req = intake(seeded_db, "legacy")
    seen = []

    class Model:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            data = json.loads(user)
            seen.append((self.role, system, data))
            if self.role == "GATHER":
                return dict(calls=[] if data["found"] else [dict(tool="documents", args=dict(doc_type="notice", query=EVENT))],
                            done=bool(data["found"]))
            if self.role == "CHECKER":
                return dict(passed=True, issues=[])
            source = data["chunks"][0]
            return dict(text="[TEST] 물통을 준비해 주세요.", evidence=[dict(chunk_id=source["chunk_id"], quote=QUOTE)])

    monkeypatch.setenv("ANSWER_GATHER", "agent")
    monkeypatch.setenv("ANSWER_WRITER", "graph")
    monkeypatch.setattr(writing, "OpenAIModel", Model)
    chunks = graph_agent._search_request(req["id"])
    state = dict(request_id=req["id"], parallel=dict(chunks=chunks, memories=[dict(content="노을과 긴바다에게 안내")]))
    state.update(graph_agent._write_request(state))
    assert graph_agent._check_request(state)["passed"]
    assert_private(seen)
    assert {role for role, *_ in seen} == {"GATHER", "DOCUMENT", "CHECKER"}
