"""[TEST] 기록 래퍼가 있어도 legacy 검색·작성·검사의 이름 가림을 유지해요."""

import json

import pytest

from agents.graphs import answer as writing
from app.modules.documents import answer, reply_service
from app.modules.requests import supervisor


@pytest.mark.parametrize("writer", ["given", "missing"])
@pytest.mark.parametrize("gather", ["fixed", "agent"])
def test_decorated_legacy_answer_binds_every_model_without_changing_globals(monkeypatch, gather, writer):
    from app.modules.documents.tools import RequestToolbox

    question = "[TEST] 하늘이가 노을에게 준비물을 알려 주나요?"
    content = "[TEST] 하늘이와 노을은 물통을 준비해요."
    source = dict(chunk_id=7, content=content, score=1)
    calls = []

    class Model:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            data = json.loads(user)
            calls.append((self.role, system, data))
            if self.role == "GATHER":
                return dict(calls=[] if data["found"] else [
                    dict(tool="documents", args=dict(doc_type="notice", query="준비물"))], done=bool(data["found"]))
            if self.role == "CHECKER":
                return dict(passed=True, issues=[])
            chunk = data["chunks"][0]
            return dict(text=chunk["content"], evidence=[dict(chunk_id=7, quote=chunk["content"])])

    monkeypatch.setenv("ANSWER_GATHER", gather)
    monkeypatch.setattr(writing, "OpenAIModel", Model)
    monkeypatch.setattr(answer, "search_documents", lambda *a, **kw: dict(chunks=[source]))
    monkeypatch.setattr(answer, "references", lambda _: dict(memories=[dict(content="노을에게 알려요")]))
    monkeypatch.setattr(answer, "request_who", lambda _: dict(child="하늘이"))
    monkeypatch.setattr(answer, "daily_note_chunks", lambda _: [])
    monkeypatch.setattr(answer, "daily_record_chunks", lambda _: [])
    monkeypatch.setattr(supervisor, "request_names", lambda _: ["노을"])
    monkeypatch.setattr(RequestToolbox, "call", lambda *a: [source])
    original_answer, original_draft = answer.answer_for_request, writing.draft_answer
    req = dict(type="inquiry", requester_id="parent", org_id="org", classroom_id="room", child_id=None,
               body=question)

    if writer == "missing":
        # [TEST] 기록 래퍼 안쪽의 주입된 본체를 writer·checker 없이 불러 기본 모델 경로를 시험해요.
        bound = []
        monkeypatch.setattr(reply_service, "draft_run", lambda *_: lambda func: bound.append(func) or func)
        reply_service.legacy_answer(req)
        calls.clear()
        result = bound[-1](req, forecast=None)
    else:
        result = reply_service.legacy_answer(req)

    assert result["check_result"]["passed"]
    assert result["text"] == content and result["evidence"][0]["quote"] == content
    assert {role for role, *_ in calls} == {"DOCUMENT", "CHECKER"} | ({"GATHER"} if gather == "agent" else set())
    for _, system, data in calls:
        assert "노을" not in system + json.dumps(data, ensure_ascii=False)
        assert "하늘이" in data["question"]
    assert req["body"] == question and source["content"] == content
    assert answer.answer_for_request is original_answer and writing.draft_answer is original_draft
    assert writing.OpenAIModel is Model
