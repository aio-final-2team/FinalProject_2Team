"""[TEST] 문의의 원문·질문 위치는 보존하고 답변 모델에만 다른 아이 이름을 가려요."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.pii_fields import pii_text

from app.core import users
from app.mock import seed
from app.modules.documents import answer, reply_service as reply
from app.modules.orchestration.interfaces import Incident, WorkItem
from app.modules.requests import commands
from tests.integration.db.test_a_sources import EVENT, ORG, PARENT, upload

QUOTE = "준비물은 물통"


@pytest.mark.parametrize("use_sources", [False, True])
def test_inquiry_names_are_local_through_search_write_check_and_rewrite(seeded_db, monkeypatch, use_sources):
    upload(f"{EVENT} {QUOTE}")
    prefix = "[TEST] 노을이가 먼저 물었어요. "
    question = f"하늘이가 노을과 바다에게 알릴 {EVENT} 준비물은? a@example.invalid"
    body = prefix + question
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=body, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
        rid = req["id"]
        version = conn.scalar(text("SELECT id FROM request_messages WHERE request_id=:id"), {"id": rid})
        source, = reply.documents(conn, ORG, PARENT, "inquiry", "notice", EVENT)
    event = Incident(ORG, rid, "request", rid, version, "inquiry", PARENT, "[TEST]")
    references = dict(memories=[{"content": "노을과 바다에게 안내해요"}], preferences=[{"content": "하늘이의 선택"}],
                      child_notes=[{"detail": {"text": "바다가 물었어요"}}],
                      prior_answer={"id": "노을", "question": question, "answer": "노을과 바다에게 알려요"})
    monkeypatch.setattr(answer, "references", lambda req, **_: references)
    calls, searches = [], []
    read = reply.documents

    def search(conn, org, scope, job, kind, query):
        searches.append(query)
        return read(conn, org, scope, job, kind, query)

    def respond(self, system, user):
        data = json.loads(user)
        calls.append((self.role, system, data))
        if self.role == "CHECKER":
            checks = sum(role == "CHECKER" for role, *_ in calls)
            return dict(passed=checks > 1, issues=[] if checks > 1 else [dict(field="누락", problem="문장을 확인해요")])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=source["chunk_id"], quote=QUOTE)],
                    no_evidence=False, conflict=False)

    monkeypatch.setattr(reply, "documents", search)
    monkeypatch.setattr(reply._Model, "json", respond)
    result = reply.draft_answer(event, WorkItem(1, "inquiry", (len(prefix), len(body))),
                                [source] if use_sources else [])
    assert [role for role, *_ in calls] == ["DOCUMENT", "CHECKER", "DOCUMENT", "CHECKER"]
    for _, system, data in calls:
        first, second = data["question"].removeprefix("하늘이가 ").split("에게 알릴", 1)[0].split("과 ")
        assert first != second and all(t.startswith("⟪") and t.endswith("⟫") for t in (first, second))
        assert data["question"] == f"하늘이가 {first}과 {second}에게 알릴 {EVENT} 준비물은? " + "■" * len("a@example.invalid")
        assert "노을" not in str({k: v for k, v in data.items() if k != "prior_answer"})
        assert "바다" not in system + str(data)
        assert "하늘" in system
        assert data["chunks"][0]["chunk_id"] == source["chunk_id"]
    for role, _, data in calls:
        if role == "DOCUMENT":
            assert data["prior_answer"]["id"] == "노을"
            assert "노을" not in data["prior_answer"]["question"] + data["prior_answer"]["answer"]
            assert "⟪" in str(data["memories"] + data["child_notes"])
    assert not any("노을" in query or "바다" in query for query in searches)
    assert references["prior_answer"]["question"] == question
    assert result.cards[0].payload["evidence"][0]["quote"] == QUOTE
    assert result.cards[0].payload["check_result"]["passed"]
    assert "⟪" not in str(result.cards[0].payload) and "○○" not in str(result.cards[0].payload)
    with seeded_db.connect() as conn:
        original = conn.execute(pii_text('SELECT r.body AS request_body,m.body AS message_body FROM requests r JOIN request_messages m ON m.request_id=r.id WHERE r.id=:id', reads=('request_body=requests.body', 'message_body=request_messages.body')), {"id": rid}).one()
    assert tuple(original) == (body, body)
