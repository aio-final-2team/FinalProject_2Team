"""T44: 임시 PG에서 기존 인계·잠금·범위·이력을 확인해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from uuid import UUID, uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text

from app import backend
from tools.mcp import tools as mcp_tools
from app.core import users
from app.core.auth import issue_token
from app.core.errors import ApiError
from app.mock import seed
from app.modules.documents import search
from app.modules.requests import requests
from tests.integration.api.test_calendar import add
from tests.integration.db.test_requests import rows
from tools.mcp.server import Session

CARD = {"request_type": "inquiry", "topic_key": "meal", "summary": "[TEST] 비공개 요약", "urgency": "urgent", "escalate_to_director": False}


@pytest.fixture(autouse=True)
def setup(seeded_db, monkeypatch):
    monkeypatch.setattr(backend, "users", users)
    monkeypatch.setattr(backend, "request_actions", requests)
    monkeypatch.setattr(backend, "document_search", search)
    monkeypatch.setattr(mcp_tools, "settings", replace(mcp_tools.settings, data_backend="db"))
    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)


def make():
    parent = users.get_user(seed.PARENT)
    req, _ = requests.create(parent, background_tasks=BackgroundTasks(), client_request_id=str(uuid4()),
        type="inquiry", body="[TEST] 문의", child_id=seed.CHILD, previous_request_id=None, trace_id="[TEST] mcp")
    return Session(issue_token(parent), req["id"]), req


def call(s, args=CARD, code=None, tool="create_card"):
    result = s.invoke(tool, args)
    body = json.loads(result.content[0].text)
    assert result.is_error == (code is not None)
    assert body["error"]["code"] == code if code else body["ok"]
    return body


def test_teacher_card_and_values_keep_risk_and_pending(seeded_db):
    s, req = make()
    result = call(s)["data"]
    cards = rows(seeded_db, "cards", req["id"])
    saved = rows(seeded_db, "requests", req["id"])[0]
    assert len(cards) == 1 and str(cards[0]["id"]) == result["card_id"]
    assert (cards[0]["kind"], cards[0]["status"], cards[0]["assignee_id"]) == ("reply_draft", "pending", seed.TEACHER)
    assert cards[0]["draft"] == {"summary": CARD["summary"]}
    assert (saved["status"], saved["topic_key"], saved["urgency"]) == ("awaiting_review", "meal", "urgent")
    assert (saved["risk_level"], saved["risk_category"]) == (req["risk_level"], req["risk_category"])
    event = [r for r in rows(seeded_db, "events", req["id"]) if r["agent_name"] == "mcp"][0]
    assert event["card_id"] == cards[0]["id"] and event["actor_id"] == seed.PARENT and event["actor_type"] == "user"
    assert event["detail"]["args"]["summary_len"] == len(CARD["summary"]) and "summary" not in event["detail"]["args"]


def test_director_report_follows_teacher_card_and_escalates(seeded_db):
    s, req = make()
    result = call(s, CARD | {"escalate_to_director": True})
    cards = rows(seeded_db, "cards", req["id"])
    assert {c["kind"] for c in cards} == {"reply_draft", "director_report"}
    report = next(c for c in cards if c["kind"] == "director_report")
    assert result["data"]["card_id"] == str(report["id"]) and report["status"] == "pending"
    assert rows(seeded_db, "requests", req["id"])[0]["status"] == "escalated"
    events = rows(seeded_db, "events", req["id"])
    created = [e for e in events if e["action"] == "created" and e["card_id"]]
    assert [next(c["kind"] for c in cards if c["id"] == e["card_id"]) for e in created] == ["reply_draft", "director_report"]
    assert next(e for e in events if e["action"] == "escalated")["detail"]["reason"] == "create_card"


def test_no_director_skips_report_like_handoff(seeded_db):
    s, req = make()
    with seeded_db.begin() as c:
        c.execute(text("UPDATE users SET is_active=false WHERE org_id=:org AND role='director'"), {"org": seed.ORG})
    result = call(s, CARD | {"escalate_to_director": True})["data"]
    cards = rows(seeded_db, "cards", req["id"])
    assert [(c["kind"], c["status"]) for c in cards] == [("reply_draft", "pending")]
    assert result["card_id"] == str(cards[0]["id"])
    assert rows(seeded_db, "requests", req["id"])[0]["status"] == "awaiting_review"


@pytest.mark.parametrize("concurrent", [False, True])
@pytest.mark.parametrize("director", [False, True])
def test_repeated_create_reuses_one_card_with_deduped_event(seeded_db, concurrent, director):
    s, req = make()
    args = CARD | {"escalate_to_director": director}
    if concurrent:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: call(s, args), range(2)))
    else:
        results = [call(s, args), call(s, args)]
    assert results[0]["data"]["card_id"] == results[1]["data"]["card_id"]
    assert len(rows(seeded_db, "cards", req["id"])) == (2 if director else 1)
    history = [e for e in rows(seeded_db, "events", req["id"]) if e["agent_name"] == "mcp"]
    assert len(history) == 2 and sum(e["detail"].get("deduped", False) for e in history) == 1
    assert len({e["detail"]["trace_id"] for e in history}) == 2


def test_closed_and_type_mismatch_are_logged_failures(seeded_db):
    s, req = make()
    call(s, CARD | {"request_type": "complaint"}, "VALIDATION_FAILED")
    with seeded_db.begin() as c:
        c.execute(text("UPDATE requests SET status='rejected' WHERE id=:id"), {"id": req["id"]})
    call(s, code="INVALID_TRANSITION")
    assert rows(seeded_db, "cards", req["id"]) == []
    history = [e for e in rows(seeded_db, "events", req["id"]) if e["agent_name"] == "mcp"]
    assert len(history) == 2 and all(e["action"] == "tool_failed" and not e["detail"]["ok"] for e in history)


@pytest.mark.parametrize("actor", [seed.PARENT_OTHER, seed.TEACHER_OTHER])
def test_request_scope_denies_other_parent_and_classroom(actor):
    _, req = make()
    with pytest.raises(ApiError) as error:
        Session(issue_token(users.get_user(actor)), req["id"])
    assert error.value.code == "NOT_FOUND"
    Session(issue_token(users.get_user(seed.TEACHER)), req["id"])


def test_scoped_search_uses_request_classroom(seeded_db):
    s, req = make()
    with seeded_db.begin() as c:
        c.execute(text("DELETE FROM document_chunks"))
        # 이 학부모가 두 반의 아이를 봐도 요청한 아이의 반으로 다시 묶여요.
        c.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:parent,'other') ON CONFLICT DO NOTHING"),
                  {"org": seed.ORG, "child": seed.CHILD_OTHER, "parent": seed.PARENT})
    own = add("db", "준비물 수건", targets=[seed.CLASS_STAR], doc_type="notice")
    add("db", "준비물 다른 반", targets=[seed.CLASS_SUN], doc_type="notice")
    args = {"kindergarten_id": str(seed.ORG), "doc_type": "notice", "query": "준비물"}
    data = call(s, args, tool="search_documents")["data"]["chunks"]
    assert data and {r["content"] for r in data} == {"준비물 수건"} and UUID(own)


def test_missing_homeroom_keeps_card_unassigned(seeded_db):
    s, req = make()
    with seeded_db.begin() as c:
        c.execute(text("DELETE FROM classroom_staff WHERE classroom_id=:class"), {"class": seed.CLASS_STAR})
    call(s)
    card = rows(seeded_db, "cards", req["id"])[0]
    assert card["status"] == "unassigned" and card["assignee_id"] is None
