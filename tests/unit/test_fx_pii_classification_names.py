"""[TEST] 이름 가림 뒤에도 인용 위치·참조·오류와 legacy 실행 규칙을 보존해요."""

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from agents.llm import ModelError
from app.modules.documents import answer, reply_service
from app.modules.requests import supervisor


def test_model_quotes_restore_repeated_names_and_leave_invalid_boundaries_untrusted():
    original = "[TEST] 긴바다에게 묻나요? 긴바다에게 또 묻나요?"

    def respond(system, user):
        masked = json.loads(user)
        token = masked["body"].removeprefix("[TEST] ").split("에게", 1)[0]
        assert token.startswith("⟪") and token.endswith("⟫")
        assert "긴바다" not in masked["body"]
        assert masked["body"] == original.replace("긴바다", token)
        assert masked["prior_answer"] == dict(id="긴바다", answer=token + "에게 알려요")
        one, two, _ = masked["body"].split("?")
        return dict(items=[dict(quote=q) for q in (one + "?", two + "?", "없는 인용")])

    model = supervisor.RequestModel(SimpleNamespace(json=respond), ["긴바다"])
    proposal = model.json("[TEST]", json.dumps(dict(body=original, prior_answer=dict(id="긴바다", answer="긴바다에게 알려요"))))
    assert [p["quote"] for p in proposal["items"]] == ["[TEST] 긴바다에게 묻나요?", " 긴바다에게 또 묻나요?", "없는 인용"]
    partial = supervisor.RequestModel(SimpleNamespace(json=lambda *_: dict(items=[dict(quote="○")])), ["긴바다"])
    assert partial.json("[TEST]", json.dumps(dict(body="긴바다")))["items"][0]["quote"] == "○"


def test_masking_preserves_model_errors_and_never_changes_the_input():
    payload = dict(question="[TEST] 노을과 하늘에게", nested=[dict(child_id="노을", title="노을에게")])

    def fail(system, user):
        data = json.loads(user)
        token = data["question"].removeprefix("[TEST] ").split("과", 1)[0]
        assert token.startswith("⟪") and token.endswith("⟫")
        assert "노을" not in data["question"]
        assert data["question"] == f"[TEST] {token}과 하늘에게"
        assert data["nested"] == [dict(child_id="노을", title=token + "에게")]
        raise ModelError("[TEST] 장애")

    with pytest.raises(ModelError, match="장애"):
        supervisor.RequestModel(SimpleNamespace(json=fail), ["노을"]).json("[TEST]", json.dumps(payload))
    assert payload["nested"][0]["title"] == "노을에게"


def test_legacy_dependency_binding_is_isolated_and_unchanged_without_other_names(monkeypatch):
    from agents.graphs import answer as writing

    original_answer, original_draft, original_model = answer.answer_for_request, writing.draft_answer, writing.OpenAIModel
    calls = []

    class Model:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            data = json.loads(user)
            calls.append(data)
            if self.role == "CHECKER":
                return dict(passed=True, issues=[])
            return dict(text="[TEST] 물통을 준비해요", evidence=[dict(chunk_id=7, quote="물통")])

    monkeypatch.setenv("ANSWER_GATHER", "fixed")
    monkeypatch.setattr(writing, "OpenAIModel", Model)
    monkeypatch.setattr(answer, "search_documents", lambda *a, **kw: dict(chunks=[dict(chunk_id=7, content="물통", score=1)]))
    monkeypatch.setattr(answer, "references", lambda _: {})
    monkeypatch.setattr(answer, "request_who", lambda _: {})
    monkeypatch.setattr(answer, "daily_note_chunks", lambda _: [])
    monkeypatch.setattr(answer, "daily_record_chunks", lambda _: [])
    monkeypatch.setattr(supervisor, "request_names", lambda req: [req["other"]])
    req = dict(type="inquiry", requester_id="parent", org_id="org", classroom_id="room", child_id=None,
               body="[TEST] 준비물은?", other="노을")
    before = original_answer(req, Model("DOCUMENT"), Model("CHECKER"))
    assert reply_service.legacy_answer(req) == before
    calls.clear()
    # 두 요청은 서로 다른 이름 목록을 사용한다. 모듈 전역 모델은 같은 객체를 유지한다.
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reply_service.legacy_answer, [dict(req, body=f"[TEST] {name}에게 준비물은?", other=name)
                                                             for name in ("노을", "긴바다")]))
    assert all(r["check_result"]["passed"] for r in results)
    assert all("노을" not in str(data) and "긴바다" not in str(data) for data in calls)
    assert answer.answer_for_request is original_answer and writing.draft_answer is original_draft
    assert writing.OpenAIModel is Model and original_model is not Model
