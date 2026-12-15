"""T44: mock 권한·계약·실제 stdio 프로토콜을 확인해요."""

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import pytest
from mcp import ClientSession, StdioServerParameters, stdio_client

from app import backend
from tools.mcp import tools as mcp_tools
from app.core.config import settings
from app.core.auth import issue_token
from app.core.errors import ApiError
from app.mock import seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_calendar import add, PERIOD
from tools.mcp.server import Session, SCHEMAS

SEARCH = {"kindergarten_id": str(seed.ORG), "doc_type": "notice", "query": "준비물"}
CARD = {"request_type": "inquiry", "topic_key": "meal", "summary": "[TEST] 비공개 요약", "urgency": "urgent", "escalate_to_director": False}
ROOT = Path(__file__).resolve().parents[3]


def session(request_id=None, user=seed.PARENT):
    return Session(issue_token(store.get_user(user)), request_id)


def call(s, name, args, code=None):
    result = s.invoke(name, args)
    assert len(result.content) == 1
    body = json.loads(result.content[0].text)
    assert result.is_error == (code is not None)
    if code:
        assert body["error"]["code"] == code and body["error"]["trace_id"]
        assert body["error"]["retryable"] == (code in ("SAVE_FAILED", "UPSTREAM_UNAVAILABLE"))
    else:
        assert body["ok"] and body["trace_id"]
    return body


def request():
    # API의 모의 처리 뒤 카드만 비워 MCP의 최초 사람 인계를 확인해요.
    req, _ = store.create_request(store.get_user(seed.PARENT), client_request_id=str(uuid4()), type="inquiry",
        body="[TEST] 문의", child_id=seed.CHILD, previous_request_id=None, trace_id=None)
    store.state().cards.clear()
    return req


def test_schemas_exactly_three_and_create_matches_document():
    listed = asyncio.run(session().list_tools()).tools
    assert [tool.name for tool in listed] == ["search_documents", "get_calendar", "create_card"]
    for tool in listed:
        assert tool.input_schema == SCHEMAS[tool.name]
        assert tool.input_schema["additionalProperties"] is False
        assert tool.input_schema["required"] == list(tool.input_schema["properties"])
    doc = (ROOT / "Docs/Step2/API_설계_문서.md").read_text()
    block = doc.split("#### 5.5.3", 1)[1].split("```json\n", 1)[1].split("```", 1)[0]
    definition = json.loads(block)
    assert SCHEMAS["create_card"] == definition["parameters"]
    assert listed[2].description == definition["description"]
    assert SCHEMAS["search_documents"]["required"] == ["kindergarten_id", "doc_type", "query"]
    assert SCHEMAS["get_calendar"]["required"] == ["from", "to"]


def test_stdio_sdk_lists_and_calls_calendar_and_search():
    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "tools.mcp.server"], cwd=ROOT,
            env={"DATA_BACKEND": "mock", "YUCHION_MCP_TOKEN": session().token,
                 "JWT_SECRET": settings.jwt_secret})
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            assert len((await client.list_tools()).tools) == 3
            for name, args in (("get_calendar", PERIOD), ("search_documents", SEARCH)):
                result = await client.call_tool(name, args)
                assert not result.is_error and json.loads(result.content[0].text)["ok"]
            bad = await client.call_tool("get_calendar", {"from": "2027-01-02", "to": "2027-01-01"})
            assert bad.is_error and json.loads(bad.content[0].text)["error"]["code"] == "VALIDATION_FAILED"
    asyncio.run(run())


@pytest.mark.parametrize("token", ["", "[TEST] forged"])
def test_invalid_token_stops_startup_without_echo(token):
    result = subprocess.run([sys.executable, "-m", "tools.mcp.server"], cwd=ROOT,
        env=os.environ | {"DATA_BACKEND": "mock", "YUCHION_MCP_TOKEN": token}, capture_output=True, text=True, timeout=20)
    assert result.returncode != 0 and "UNAUTHENTICATED" in result.stderr and not result.stdout
    assert not token or token not in result.stderr


@pytest.mark.parametrize("changed", ["token_version", "org_id", "role", "is_active"])
def test_authentication_rechecked_each_call(changed):
    s = session()
    user = store.get_user(seed.PARENT)
    setattr(user, changed, {"token_version": user.token_version + 1, "org_id": uuid4(), "role": "teacher", "is_active": False}[changed])
    call(s, "get_calendar", PERIOD, "UNAUTHENTICATED")
    assert not [e for e in store.state().events if e.agent_name == "mcp"]


def test_search_parent_visibility_and_limit():
    store.state().documents.clear()
    store.state().chunks.clear()
    own = add("mock", "준비물 수건", targets=[seed.CLASS_STAR], doc_type="notice")
    common = add("mock", "준비물 물통", doc_type="notice")
    add("mock", "준비물 다른 반", targets=[seed.CLASS_SUN], doc_type="notice")
    add("mock", "준비물 내부", visibility="staff", doc_type="notice")
    data = call(session(), "search_documents", SEARCH)["data"]["chunks"]
    assert {r["document_title"] for r in data} == {"[TEST] 가상 일정"}
    assert {r["content"] for r in data} == {"준비물 수건", "준비물 물통"} and own != common
    for _ in range(7):
        add("mock", "준비물 물통", doc_type="notice")
    assert len(call(session(), "search_documents", SEARCH)["data"]["chunks"]) == 5


@pytest.mark.parametrize("over,code", [({"kindergarten_id": str(uuid4())}, "NOT_FOUND"),
    ({"doc_type": "wrong"}, "VALIDATION_FAILED"), ({"query": "x" * 101}, "VALIDATION_FAILED"),
    ({"query": ""}, "VALIDATION_FAILED"), ({"query": "  "}, "VALIDATION_FAILED"),
    ({"request_id": "extra"}, "VALIDATION_FAILED")])
def test_search_errors(over, code):
    call(session(), "search_documents", SEARCH | over, code)


def test_calendar_matches_api_and_rejects_bad_period(client, parent):
    s = Session(parent["Authorization"].split()[1])
    assert call(s, "get_calendar", PERIOD)["data"] == client.get(BASE + "/calendar", headers=parent, params=PERIOD).json()
    for args in ({"from": "2026-12-02", "to": "2026-12-01"}, PERIOD | {"from": "bad"}):
        call(s, "get_calendar", args, "VALIDATION_FAILED")


def test_event_success_failure_one_each_and_summary_redacted():
    req = request()
    s = session(req.id)
    ok = call(s, "create_card", CARD)
    bad = call(s, "create_card", CARD | {"summary": "x" * 301}, "VALIDATION_FAILED")
    events = [e for e in store.state().events if e.agent_name == "mcp"]
    assert [e.action for e in events] == ["tool_called", "tool_failed"]
    for event, body in zip(events, [ok, bad]):
        assert event.actor_id == seed.PARENT and event.actor_type == "user" and event.request_id == req.id
        assert event.detail["via"] == "mcp" and type(event.detail["duration_ms"]) is int
        assert event.detail["trace_id"] == (body.get("trace_id") or body["error"]["trace_id"])
        assert "summary" not in event.detail["args"] and "summary_len" in event.detail["args"]
    assert CARD["summary"] not in json.dumps([e.detail for e in events])
    assert events[0].card_id and req.status == "awaiting_review" and req.urgency == "urgent"


def test_search_history_keeps_query_length_only():
    secret = "[TEST] 김하늘 010-0000-0000 알레르기 준비물"
    call(session(), "search_documents", SEARCH | {"query": secret})
    event = [e for e in store.state().events if e.agent_name == "mcp"][-1]
    assert "query" not in event.detail["args"] and event.detail["args"]["query_len"] == len(secret)
    assert secret not in json.dumps(event.detail, ensure_ascii=False)


def test_create_needs_scope_and_foreign_request_hidden():
    call(session(), "create_card", CARD, "FORBIDDEN_SCOPE")
    req = request()
    with pytest.raises(ApiError) as error:
        session(req.id, seed.PARENT_OTHER)
    assert error.value.code == "NOT_FOUND"


@pytest.mark.parametrize("tool,code", [("get_calendar", "UPSTREAM_UNAVAILABLE"), ("create_card", "SAVE_FAILED")])
def test_unexpected_failure_envelope_and_history_fail_soft(monkeypatch, tool, code):
    req = request()
    s = session(req.id)
    def fail(*a, **kw):
        raise RuntimeError("[TEST] 내부 오류")
    monkeypatch.setattr(backend.calendar if tool == "get_calendar" else mcp_tools,
                        "listing" if tool == "get_calendar" else "create", fail)
    result = call(s, tool, PERIOD if tool == "get_calendar" else CARD, code)
    assert "내부 오류" not in json.dumps(result, ensure_ascii=False)
    monkeypatch.setattr(mcp_tools, "event", fail)
    assert call(s, "search_documents", SEARCH)["ok"]


def test_mock_director_and_dedup_keep_two_cards():
    req = request()
    s = session(req.id)
    first = call(s, "create_card", CARD | {"escalate_to_director": True})
    second = call(s, "create_card", CARD)
    assert second["data"]["deduped"] and req.status == "escalated"
    cards = store.cards_of(req.id)
    assert {c.kind for c in cards} == {"reply_draft", "director_report"}
    assert first["data"]["card_id"] == second["data"]["card_id"]


def test_mock_no_director_skips_report(monkeypatch):
    req = request()
    monkeypatch.setattr(store, "director_of", lambda org_id: None)
    result = call(session(req.id), "create_card", CARD | {"escalate_to_director": True})
    assert [c.kind for c in store.cards_of(req.id)] == ["reply_draft"] and req.status == "awaiting_review"
    assert result["data"]["card_id"] == str(store.cards_of(req.id)[0].id)
