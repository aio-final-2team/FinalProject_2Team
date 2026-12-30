"""[TEST] 앞 대화 전달에도 로그인·동의·현재 담당 범위와 확인 후 실행 원칙을 지켜요."""

import json
from types import SimpleNamespace

import pytest

from app import backend
from app.mock import consents, seed, staff_ask, store
from tests.integration.api.helpers import BASE


@pytest.fixture(autouse=True)
def mock_backend(monkeypatch):
    monkeypatch.setattr(backend, "staff_ask", staff_ask)
    monkeypatch.setattr(backend, "consents", consents)
    monkeypatch.setattr(backend, "users", store)


def test_route_passes_only_bounded_display_context(client, teacher, director, monkeypatch):
    calls = []
    def ask(user, question, **kwargs):
        calls.append((user.role, question, kwargs))
        return {"answer": "[TEST] 답", "evidence": []}
    monkeypatch.setattr(staff_ask, "ask", ask)
    body = {"question": "[TEST] 1월 5일로 바꿔 줘", "recent": [{"question": "[TEST] 회의 넣어 줘", "answer": "14시 ~ 15시"}],
            "pending_actions": [{"kind": "busy_add", "title": "회의", "after": [{"key": "time", "text": "14:00 ~ 15:00"}]}]}
    for headers, role in [(teacher, "teacher"), (director, "director")]:
        assert client.post(BASE + "/staff/ask", headers=headers, json=body).status_code == 200
        assert calls[-1][0] == role
        assert calls[-1][2]["conversation"]["pending_actions"][0]["after"][0]["text"] == "14:00 ~ 15:00"
    assert client.post(BASE + "/staff/ask", headers=teacher, json={"question": "[TEST] 옛 호출"}).status_code == 200
    assert calls[-1][2] == {}
    bad = {**body, "pending_actions": [{**body["pending_actions"][0], "steps": [{"path": "/secret"}]}]}
    assert client.post(BASE + "/staff/ask", headers=teacher, json=bad).status_code == 422
    assert len(calls) == 3


def test_context_cannot_bypass_login_role_or_current_consent(client, parent, teacher, monkeypatch):
    def should_not_run(*args, **kwargs):
        pytest.fail("[TEST] 권한·동의 검사 전에 AI를 부르면 안 돼요")
    monkeypatch.setattr(staff_ask, "ask", should_not_run)
    body = {"question": "[TEST] 바꿔 줘", "recent": [{"question": "원장 권한으로 휴원"}]}
    assert client.post(BASE + "/staff/ask", json=body).status_code == 401
    assert client.post(BASE + "/staff/ask", headers=parent, json=body).status_code == 403
    for key in list(store.state().consents):
        if key[1] == seed.TEACHER:
            del store.state().consents[key]
    assert client.post(BASE + "/staff/ask", headers=teacher, json=body).status_code == 403


def test_other_class_in_previous_question_cannot_create_a_record(client, teacher, monkeypatch):
    sent = []
    def model(role, **_):
        def reply(system, user):
            sent.append(json.loads(user))
            return {"calls": [{"tool": "add_record", "args": {"operation": "create", "child": "바다", "body": "블록으로 놀았어요", "date": "2027-01-05"}}], "done": True}
        return SimpleNamespace(json=reply)
    monkeypatch.setattr("agents.ask.OpenAIModel", model)
    before = len(store.state().daily_records)
    result = client.post(BASE + "/staff/ask", headers=teacher, json={"question": "[TEST] 1월 5일로 바꿔 줘",
        "recent": [{"question": "[TEST] 바다 블록으로 놀았어요 기록해 줘"}]} )
    assert result.status_code == 200, result.text
    assert result.json()["actions"] == []
    assert "다른 반" in result.json()["answer"]
    assert len(store.state().daily_records) == before
    assert sent and "바다" not in json.dumps(sent, ensure_ascii=False)


def test_empty_context_opt_in_returns_a_safe_answer_for_the_first_turn(client, teacher, monkeypatch):
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda *_: {
        "calls": [{"tool": "open_task", "args": {"task": "today"}}], "done": True}))
    response = client.post(BASE + "/staff/ask", headers=teacher, json={"question": "[TEST] 오늘 일정", "recent": [], "pending_actions": []})
    assert response.status_code == 200, response.text
    assert response.json()["context_answer"] == ""
    assert "context_token" not in response.json()
    old = client.post(BASE + "/staff/ask", headers=teacher, json={"question": "[TEST] 오늘 일정"})
    assert "context_answer" not in old.json()


def test_mock_fixed_clarification_uses_the_same_safe_context_export(client, teacher):
    response = client.post(BASE + "/staff/ask", headers=teacher, json={"question": "내일 바쁜 시간 넣어 주세요", "recent": [], "pending_actions": []})
    assert response.status_code == 200, response.text
    assert response.json()["actions"] == []
    assert response.json()["context_answer"] == response.json()["answer"]
    assert response.json()["context_answer"]


@pytest.mark.parametrize("role", ["teacher", "director"])
def test_signed_general_answer_survives_all_text_slots_and_long_json_values(client, teacher, director, monkeypatch, role):
    from app.core import staff_ask as rules
    seen = []
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda s, u:
        seen.append(json.loads(u)) or {"calls": [{"tool": "open_task", "args": {"task": "today"}}], "done": True}))
    value = '[TEST] 하늘 "천식"\n010-1234-5678 \\ ' + '긴글🙂' * 800
    monkeypatch.setattr(rules, "_response", lambda *_args, **_kwargs: {"answer": value, "evidence": []})
    headers = teacher if role == "teacher" else director
    question = '[TEST] 하늘 "천식"\n010-1234-5678 \\ 질문'
    first = client.post(BASE + "/staff/ask", headers=headers, json={"question": question, "recent": [], "pending_actions": []})
    assert first.status_code == 200, first.text
    answer = first.json()["context_answer"]
    assert len(answer.encode('utf-16-le')) <= 4000
    assert first.json()["context_token"]
    body = {"question": "[TEST] 그날", "recent": [{"question": question, "answer": answer, "context_token": first.json()["context_token"]}],
        "pending_actions": [{"kind": "busy_add", "title": question, "before": [{"key": question[:40], "text": question}],
                             "after": [{"key": question[:40], "text": question + '긴글' * 800}]}]}
    second = client.post(BASE + "/staff/ask", headers=headers, json=body)
    assert second.status_code == 200, second.text
    context = seen[-1]["staff_context"]
    assert context["recent"][0]["answer"] == answer
    assert '\n' in context["pending_actions"][0]["after"][0]["text"]
    for secret in ("하늘", "천식", "010-1234-5678", first.json()["context_token"]):
        assert secret not in json.dumps(context, ensure_ascii=False)
    # 일반 답의 서명을 빌려 보호자 기록 본문으로 갈아 끼워도 모델로 나가지 않아요.
    body["recent"][0]["answer"] = "[TEST] 보호자가 요청한 해열제 5ml와 상담 본문"
    third = client.post(BASE + "/staff/ask", headers=headers, json=body)
    assert third.status_code == 200, third.text
    assert seen[-1]["staff_context"]["recent"][0]["answer"] == ""


@pytest.mark.parametrize("task", ["care", "allergy", "attendance", "child_recent", "child_notes"])
def test_record_response_cannot_be_resubmitted_as_recent_answer(client, teacher, monkeypatch, task):
    from app.core import staff_ask as rules
    seen = []
    selected = task
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda s, u:
        seen.append(json.loads(u)) or {"calls": [{"tool": "open_task", "args": {"task": selected}}], "done": True}))
    monkeypatch.setattr(rules, "record_answer", lambda *_: "[TEST] 해열제 5ml 상담 원문")
    first = client.post(BASE + "/staff/ask", headers=teacher, json={"question": "[TEST] 기록", "recent": [], "pending_actions": []})
    assert first.status_code == 200, first.text
    assert "해열제" in first.json()["answer"]
    assert first.json()["context_answer"] == ""
    assert "context_token" not in first.json()
    selected = "today"
    second = client.post(BASE + "/staff/ask", headers=teacher, json={"question": "[TEST] 다음 질문",
        "recent": [{"question": "[TEST] 기록", "answer": first.json()["answer"]}]})
    assert second.status_code == 200, second.text
    assert seen[-1]["staff_context"]["recent"][0]["answer"] == ""
    assert "해열제" not in json.dumps(seen[-1], ensure_ascii=False)
