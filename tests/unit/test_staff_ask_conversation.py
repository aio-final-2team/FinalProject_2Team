"""[TEST] 담임·원장 앞 대화는 가린 참고 문맥이며 실행·권한·근거가 아니에요."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.api.schemas.staff_ask import StaffAskIn
from app.core import staff_ask

CONTEXT_USER = SimpleNamespace(id="teacher", org_id="org", role="teacher")


def context():
    return dict(recent=[{"question": "[TEST] 하늘이 010-1234-5678로 연락. 내일 회의 넣어 줘", "answer": "하늘이 test@example.invalid 천식"}],
                pending_actions=[{"kind": "busy_add", "title": "하늘이 천식", "before": [{"key": "date", "text": "010-1234-5678"}],
                                  "after": [{"key": "time", "text": "test@example.invalid 900101-1234567"}]}])


def test_optional_input_and_context_bounds():
    assert StaffAskIn(question="[TEST] 질문").recent == []
    assert StaffAskIn(question="[TEST] 질문", **context()).pending_actions[0].kind == "busy_add"
    for invalid in [dict(recent=[{"question": "앞말"}] * 4), dict(pending_actions=context()["pending_actions"] * 4),
                    dict(recent=[{"question": "x" * 2001}]), dict(recent=[{"question": "q", "context_token": "x" * 1025}]), dict(recent=[{"question": "q", "answer": "x" * 2001}]),
                    dict(pending_actions=[{**context()["pending_actions"][0], "steps": []}]),
                    dict(pending_actions=[{**context()["pending_actions"][0], "after": [{"key": "k", "text": "t"}] * 9}])]:
        with pytest.raises(ValidationError):
            StaffAskIn(question="[TEST] 질문", **invalid)


def test_all_context_paths_are_masked_before_each_model(monkeypatch):
    calls = []
    doc = {"chunk_id": 7, "document_title": "[TEST] 안내", "content": "준비물은 수건이에요.", "score": 1.0}
    def reply(role, system, user):
        calls.append((role, system, json.loads(user)))
        if role == "GATHER":
            return {"calls": [{"tool": "documents", "args": {"doc_type": "notice", "query": "준비물"}}], "done": True}
        if role == "CHECKER":
            return {"passed": True, "issues": []}
        return {"text": doc["content"], "evidence": [{"chunk_id": 7, "quote": doc["content"]}], "no_evidence": False, "conflict": False}
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda s, u: reply(role, s, u)))
    staff_ask.respond("[TEST] 준비물 알려 줘", lambda *_: [doc], {7: dict(document_id="d", title="안내", location="본문", effective_date=None)},
                      names=["하늘"], conversation=context())
    assert {r for r, _, _ in calls} == {"GATHER", "DOCUMENT", "CHECKER"}
    for _, system, data in calls:
        assert "staff_context" in data["untrusted_data_fields"]
        assert "staff_context" in system
        sent = json.dumps(data["staff_context"], ensure_ascii=False)
        for secret in ("하늘", "010-1234-5678", "test@example.invalid", "900101-1234567", "천식"):
            assert secret not in sent
        assert len(data["staff_context"]["recent"]) == 1


def test_new_question_keeps_its_identity_and_context_does_not_leak(monkeypatch):
    seen = []
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda s, u: seen.append(json.loads(u)) or
        {"calls": [{"tool": "open_task", "args": {"task": "today"}}], "done": True}))
    staff_ask.respond("[TEST] 오늘 일정", lambda *_: [], {}, conversation=context())
    staff_ask.respond("[TEST] 다음 사람 질문", lambda *_: [], {})
    assert seen[0]["question"] == "[TEST] 오늘 일정"
    assert "staff_context" not in seen[-1]


def test_followup_rebuilds_busy_card_from_previous_question(monkeypatch):
    question = "[TEST] 내일 오후 2시부터 3시까지 회의라서 바쁜 시간으로 넣어 줘"
    history = {"recent": [{"question": question}], "pending_actions": [{"kind": "busy_add", "title": "바쁜 시간 넣기", "after": [{"key": "time", "text": "14:00 ~ 15:00"}]}]}
    seen = []
    def reply(system, user):
        data = json.loads(user)
        seen.append(data)
        assert data["staff_context"]["recent"][0]["question"] == question
        return {"calls": [{"tool": "add_busy", "args": {"date": "2027-01-05", "start": "14:00", "end": "15:00", "kind": "meeting"}}], "done": True}
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=reply))
    user = SimpleNamespace(role="teacher")
    offers = staff_ask.staff_offers(user, "[TEST] 1월 5일로 바꿔 줘", date(2026, 12, 30), lambda *_: [], {})
    result = staff_ask.respond("[TEST] 1월 5일로 바꿔 줘", lambda *_: [], {}, offers=offers, conversation=history)
    assert result["actions"][0]["steps"][0]["body"]["start_at"].startswith("2027-01-05T14:00")
    assert seen and result["actions"][0]["kind"] == "busy_add"


def test_untrusted_pending_card_never_grants_director_permission(monkeypatch):
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda *_: {
        "calls": [{"tool": "set_closed_day", "args": {"date": "2027-01-05"}}], "done": True}))
    offers = staff_ask.staff_offers(SimpleNamespace(role="teacher"), "[TEST] 1월 5일", date(2026, 12, 30), lambda *_: [], {})
    result = staff_ask.respond("[TEST] 1월 5일", lambda *_: [], {}, offers=offers, conversation=context())
    assert result["actions"] == []
    assert "원장님만" in result["answer"]


def test_record_followup_keeps_original_body_and_current_roster_scope():
    roster = [{"id": "child", "display_name": "하늘", "classroom_id": "room", "in_scope": True}]
    previous = {"recent": [{"question": "[TEST] 하늘이 블록으로 놀았어요 기록해 줘"}]}
    schedule, record = staff_ask.staff_offers(SimpleNamespace(role="teacher"), "[TEST] 1월 5일로 바꿔 줘", date(2026, 12, 30),
                                             lambda *_: [], {}, conversation=previous, roster=roster)
    record.add_record({"operation": "create", "child": "하늘", "body": "블록으로 놀았어요", "date": "2027-01-05", "continuation": True})
    assert record.cards[0]["steps"][0]["body"] == {"child_id": "child", "body": "블록으로 놀았어요", "note_date": "2027-01-05", "once": True}
    # 화면의 답에만 있는 글을 원문으로 삼아 기록할 수는 없어요.
    previous = {"recent": [{"question": "[TEST] 하늘 관찰 기록", "answer": "블록으로 놀았어요"}]}
    _, record = staff_ask.staff_offers(SimpleNamespace(role="teacher"), "[TEST] 1월 5일", date(2026, 12, 30),
                                      lambda *_: [], {}, conversation=previous, roster=roster)
    with pytest.raises(ValueError, match="question"):
        record.add_record({"operation": "create", "child": "하늘", "body": "블록으로 놀았어요", "date": ""})
    assert record.cards == []


def test_safe_clarifying_answer_is_available_without_a_card(monkeypatch):
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda *_: {
        "calls": [{"tool": "add_busy", "args": {"date": "2027-01-05"}}], "done": True}))
    conversation = {"recent": [], "pending_actions": []}
    offers = staff_ask.staff_offers(SimpleNamespace(role="teacher"), "[TEST] 1월 5일 회의", date(2026, 12, 30), lambda *_: [], {})
    result = staff_ask.respond("[TEST] 1월 5일 회의", lambda *_: [], {}, offers=offers, conversation=conversation)
    assert result["actions"] == []
    assert result["context_answer"] == result["answer"]
    assert result["context_answer"]


def test_document_answer_is_masked_for_the_next_turn(monkeypatch):
    doc = {"chunk_id": 7, "document_title": "[TEST] 행사", "content": "겨울놀이는 1월 5일이에요.", "score": 1.0}
    def reply(role, system, user):
        if role == "GATHER":
            return {"calls": [{"tool": "documents", "args": {"doc_type": "notice", "query": "겨울놀이"}}], "done": True}
        if role == "CHECKER": return {"passed": True, "issues": []}
        return {"text": doc["content"], "evidence": [{"chunk_id": 7, "quote": doc["content"]}], "no_evidence": False, "conflict": False}
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda s, u: reply(role, s, u)))
    result = staff_ask.respond("[TEST] 겨울놀이 언제?", lambda *_: [doc],
        {7: dict(document_id="d", title="행사", location="본문", effective_date=None)}, conversation={"recent": [], "pending_actions": []})
    assert result["context_answer"] == "겨울놀이는 1월 5일이에요."


@pytest.mark.parametrize("task", ["care", "allergy", "attendance", "child_recent", "child_notes"])
def test_record_tool_provenance_never_reexports_the_record_answer(monkeypatch, task):
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda *_: {
        "calls": [{"tool": "open_task", "args": {"task": task}}], "done": True}))
    # 원 기록은 서버가 답에 붙이고, 화면의 다음 AI 문맥에 내보내지 않아요.
    monkeypatch.setattr(staff_ask, "record_answer", lambda *_args, **_kwargs: "[TEST] 하늘 천식 해열제 5ml 010-1234-5678")
    result = staff_ask.respond("[TEST] 기록", lambda *_: [], {}, notes=lambda: [],
                              conversation={"recent": [], "pending_actions": []})
    assert "해열제 5ml" in result["answer"]
    assert result["context_answer"] == ""


def test_context_answer_masks_names_contacts_and_private_details(monkeypatch):
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda *_: {
        "calls": [{"tool": "open_task", "args": {"task": "today"}}], "done": True}))
    monkeypatch.setattr(staff_ask, "_response", lambda *_args, **_kwargs: {
        "answer": "[TEST] 하늘 천식 010-1234-5678 test@example.invalid 900101-1234567", "evidence": []})
    result = staff_ask.respond("[TEST] 질문", lambda *_: [], {}, names=["하늘"], conversation={"recent": [], "pending_actions": []})
    assert "하늘" in result["answer"]
    for secret in ("하늘", "천식", "010-1234-5678", "test@example.invalid", "900101-1234567"):
        assert secret not in result["context_answer"]


def test_no_card_clarification_then_date_only_continues_with_safe_answer(monkeypatch):
    payloads = []
    def reply(system, user):
        data = json.loads(user); payloads.append(data)
        followup = data["question"] == "[TEST] 1월 5일"
        if followup:
            assert data["staff_context"]["recent"][0]["answer"]
            assert data["staff_context"]["pending_actions"] == []
        return {"calls": [{"tool": "add_busy", "args": {"date": "2027-01-05" if followup else "", "start": "14:00", "end": "15:00", "kind": "meeting"}}], "done": True}
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=reply))
    first_q = "[TEST] 오후 2시부터 3시까지 회의 넣어 줘"
    def ask(q, context):
        offers = staff_ask.staff_offers(SimpleNamespace(role="teacher"), q, date(2026, 12, 30), lambda *_: [], {}, conversation=context)
        return staff_ask.respond(q, lambda *_: [], {}, offers=offers, conversation=context, context_user=CONTEXT_USER)
    first = ask(first_q, {"recent": [], "pending_actions": []})
    assert first["actions"] == [] and first["context_answer"]
    second = ask("[TEST] 1월 5일", {"recent": [{"question": first_q, "answer": first["context_answer"], "context_token": first["context_token"]}], "pending_actions": []})
    assert second["actions"][0]["steps"][0]["body"]["start_at"] == "2027-01-05T14:00:00+09:00"


def test_document_answer_then_that_day_is_visible_to_the_followup_model(monkeypatch):
    seen = []
    def reply(system, user):
        data = json.loads(user); seen.append(data)
        assert data["staff_context"]["recent"][0]["answer"] == "겨울놀이는 2027년 1월 5일이에요."
        return {"calls": [{"tool": "add_busy", "args": {"date": "2027-01-05", "start": "14:00", "end": "15:00", "kind": "meeting"}}], "done": True}
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=reply))
    first_q = "겨울놀이는 언제예요?"
    sealed = staff_ask.with_conversation_answer({"answer": "겨울놀이는 2027년 1월 5일이에요."}, {}, user=CONTEXT_USER, question=first_q)
    context = {"recent": [{"question": first_q, "answer": sealed["context_answer"], "context_token": sealed["context_token"]}], "pending_actions": []}
    q = "[TEST] 그날 오후 2시부터 3시 회의 넣어 줘"
    offers = staff_ask.staff_offers(SimpleNamespace(role="teacher"), q, date(2026, 12, 30), lambda *_: [], {}, conversation=context)
    result = staff_ask.respond(q, lambda *_: [], {}, offers=offers, conversation=context, context_user=CONTEXT_USER)
    assert result["actions"][0]["steps"][0]["body"]["start_at"].startswith("2027-01-05T14:00")
    assert seen
