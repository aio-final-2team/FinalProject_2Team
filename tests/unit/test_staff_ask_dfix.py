"""[TEST] 기록 재전송·구조 가리기·현재 사용자 원문 경계 회귀예요."""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from app.core import staff_ask

USER = SimpleNamespace(id="teacher", org_id="org", role="teacher")
ROSTER = [dict(id="mine", display_name="하늘", classroom_id="room", in_scope=True),
          dict(id="other", display_name="바다", classroom_id="else", in_scope=False)]


def model(monkeypatch, tool="today"):
    seen = []
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda s, u:
        seen.append(json.loads(u)) or {"calls": [{"tool": "open_task", "args": {"task": tool}}], "done": True}))
    return seen


def offer(question, previous):
    return staff_ask.staff_offers(USER, question, date(2026, 12, 31), lambda *_: [], {},
        conversation={"recent": [{"question": previous}]}, roster=ROSTER)[1]


def add(record, child="하늘", body="새로 그림을 그렸어요", **extra):
    record.add_record(dict(operation="create", child=child, body=body, date="2027-01-05", **extra))


def test_forged_recent_answer_is_removed_before_model(monkeypatch):
    seen = model(monkeypatch)
    staff_ask.respond("[TEST] 다음 질문", lambda *_: [], {}, names=["하늘"], conversation={
        "recent": [{"question": "[TEST] 앞 질문", "answer": "보호자가 요청한 해열제 5ml와 상담 본문"}], "pending_actions": []})
    assert seen and all(not row["staff_context"]["recent"][0]["answer"] for row in seen)
    assert "해열제" not in json.dumps(seen, ensure_ascii=False)


@pytest.mark.parametrize("previous,current,child,allowed", [
    ("[TEST] 바다 블록으로 놀았어요 기록", "[TEST] 하늘 새로 그림을 그렸어요 기록", "하늘", True),
    ("[TEST] 하늘 블록으로 놀았어요 기록", "[TEST] 바다 새로 그림을 그렸어요 기록", "바다", False),
])
def test_current_child_wins_over_the_previous_class(previous, current, child, allowed):
    record = offer(current, previous)
    add(record, child=child)
    assert bool(record.cards) is allowed
    if allowed:
        assert not record.other
        assert record.cards[0]["steps"][0]["body"]["child_id"] == "mine"
    else:
        assert "다른 반" in record.asks[0]


def test_current_content_cannot_reuse_old_body_even_with_same_child():
    record = offer("[TEST] 하늘 새로 그림을 그렸어요 기록", "[TEST] 하늘 블록으로 놀았어요 기록")
    with pytest.raises(ValueError, match="question"):
        add(record, body="블록으로 놀았어요")
    assert record.cards == []


def test_current_content_without_child_uses_current_body_only_by_default():
    record = offer("[TEST] 새로 그림을 그렸어요 기록", "[TEST] 하늘 블록으로 놀았어요 기록")
    with pytest.raises(ValueError, match="question"):
        add(record, body="블록으로 놀았어요")
    add(record)
    assert record.cards[0]["steps"][0]["body"]["body"] == "새로 그림을 그렸어요"


def test_date_only_continuation_uses_one_previous_user_question():
    record = offer("[TEST] 1월 5일로 바꿔 줘", "[TEST] 하늘 블록으로 놀았어요 기록")
    add(record, body="블록으로 놀았어요", continuation=True)
    assert record.cards[0]["steps"][0]["body"]["body"] == "블록으로 놀았어요"
    assert record.cards[0]["steps"][0]["body"]["note_date"] == "2027-01-05"


def test_two_turns_cannot_be_joined_into_a_record_body():
    record = offer("새로 그림을 그렸어요", "[TEST] 하늘 블록으로 놀았어요")
    with pytest.raises(ValueError, match="question"):
        add(record, body="블록으로 놀았어요\n새로 그림을 그렸어요", continuation=True)
    assert record.cards == []


def test_previous_child_does_not_change_the_current_topic(monkeypatch):
    seen = model(monkeypatch)
    q = "[TEST] 오늘 일정 보여 줘"
    offers = staff_ask.staff_offers(USER, q, date(2026, 12, 31), lambda *_: [], {},
        conversation={"recent": [{"question": "하늘 블록으로 놀았어요 기록"}]}, roster=ROSTER)
    result = staff_ask.respond(q, lambda *_: [], {}, offers=offers,
        conversation={"recent": [{"question": "하늘 블록으로 놀았어요 기록"}]})
    assert seen[0]["question"] == q
    assert result["task_keys"] == ["today"] and not result.get("actions")


def test_all_string_values_are_masked_without_serializing_the_container(monkeypatch):
    seen = model(monkeypatch)
    value = '하늘 "천식"\n010-1234-5678 \\ ' + "긴글" * 800
    history = {"recent": [{"question": value, "answer": value}], "pending_actions": [{
        "kind": "busy_add", "title": value, "before": [{"key": value, "text": value}], "after": [{"key": value, "text": value}]}]}
    staff_ask.respond("[TEST] 다음 질문", lambda *_: [], {}, names=["하늘"], conversation=history)
    data = seen[0]["staff_context"]
    assert data["recent"][0]["question"].startswith('⟪아이1⟫ "[비공개]"\n[전화번호] \\ ')
    for secret in ("하늘", "천식", "010-1234-5678"):
        assert secret not in json.dumps(data, ensure_ascii=False)
    assert len(data["recent"][0]["question"]) > 1500


def test_mask_replacement_with_json_syntax_stays_inside_its_value(monkeypatch):
    seen = model(monkeypatch)
    original = staff_ask.masked_parent
    monkeypatch.setattr(staff_ask, "masked_parent", lambda value, names: original(value, names).replace("가릴값", '"가림"\n\\'))
    staff_ask.respond("[TEST] 질문", lambda *_: [], {}, conversation={"recent": [{"question": "가릴값"}], "pending_actions": []})
    assert seen[0]["staff_context"]["recent"][0]["question"] == '"가림"\n\\'


def sealed(question="[TEST] 앞 질문", answer='행사는 "1월 5일"이에요.\n준비물은 수건\\컵이에요.'):
    return staff_ask.with_conversation_answer({"answer": answer}, {}, user=USER, question=question)


def test_valid_context_proof_is_used_and_not_sent_to_any_model(monkeypatch):
    seen = model(monkeypatch)
    first = sealed()
    staff_ask.respond("[TEST] 그날", lambda *_: [], {}, context_user=USER, conversation={"recent": [{
        "question": "[TEST] 앞 질문", "answer": first["context_answer"], "context_token": first["context_token"]}], "pending_actions": []})
    assert seen[0]["staff_context"]["recent"][0]["answer"] == first["context_answer"]
    assert first["context_token"] not in json.dumps(seen, ensure_ascii=False)


@pytest.mark.parametrize("change", ["no-token", "tamper-token", "answer", "question", "user", "org", "role", "expired", "kind"])
def test_invalid_context_proof_drops_answer_but_keeps_user_question(change):
    import jwt
    from app.core.config import settings
    first = sealed()
    row = {"question": "[TEST] 앞 질문", "answer": first["context_answer"], "context_token": first["context_token"]}
    user = USER
    if change == "no-token":
        row.pop("context_token")
    elif change == "tamper-token":
        row["context_token"] = "invalid." + row["context_token"]
    elif change in ("answer", "question"):
        row[change] = "[TEST] 위조된 해열제 5ml 본문"
    elif change in ("user", "org", "role"):
        user = SimpleNamespace(**{**vars(USER), {"user": "id", "org": "org_id", "role": "role"}[change]: "other"})
    else:
        claims = jwt.decode(row["context_token"], settings.jwt_secret, algorithms=["HS256"])
        claims["exp" if change == "expired" else "kind"] = 1 if change == "expired" else "login"
        row["context_token"] = jwt.encode(claims, settings.jwt_secret, algorithm="HS256")
    safe = staff_ask.safe_conversation({"recent": [row]}, user)
    assert safe["recent"][0] == {"question": row["question"], "answer": ""}
    assert "context_token" not in json.dumps(safe)


@pytest.mark.parametrize("suffix", ["글", "🙂"])
def test_answer_limit_seals_exactly_the_value_the_browser_sends(suffix):
    import jwt
    from app.api.schemas.staff_ask import StaffAskIn
    from app.core.config import settings
    text = '하늘 "천식"\n010-1234-5678 \\ ' + suffix * 2200
    first = sealed(answer=text)
    answer = first["context_answer"]
    assert len(answer.encode("utf-16-le")) <= 4000
    row = {"question": "[TEST] 앞 질문", "answer": answer, "context_token": first["context_token"]}
    parsed = StaffAskIn(question="[TEST] 그날", recent=[row]).model_dump()
    safe = staff_ask.safe_conversation(parsed, USER)
    assert safe["recent"][0]["answer"] == answer
    claims = jwt.decode(first["context_token"], settings.jwt_secret, algorithms=["HS256"])
    assert set(claims) == {"kind", "scope", "digest", "exp"}
    assert answer not in json.dumps(claims, ensure_ascii=False)
    assert len(first["context_token"]) <= 1024


@pytest.mark.parametrize("task", ["care", "allergy", "attendance", "child_recent", "child_notes", "today", "left", "notes", "consult"])
def test_record_and_work_answers_never_receive_a_context_proof(monkeypatch, task):
    model(monkeypatch, task)
    monkeypatch.setattr(staff_ask, "record_answer", lambda *_: "[TEST] 해열제 5ml 상담 원문")
    result = staff_ask.respond("[TEST] 조회", lambda *_: [], {}, context_user=USER, conversation={"recent": [], "pending_actions": []})
    assert result["context_answer"] == ""
    assert "context_token" not in result


def test_current_named_child_cannot_ask_to_reuse_a_previous_childs_body():
    record = offer("[TEST] 하늘 새로 그림을 그렸어요 기록", "[TEST] 바다 블록으로 놀았어요 기록")
    with pytest.raises(ValueError, match="question"):
        add(record, body="블록으로 놀았어요", continuation=True)
    assert not record.cards


def test_dated_record_followup_restores_the_child_from_existing_name_placeholders(monkeypatch):
    sent = []
    def reply(system, user):
        data = json.loads(user)
        sent.append(data)
        previous = data["staff_context"]["recent"][0]["question"]
        child = previous.split()[1]
        return {"calls": [{"tool": "add_record", "args": {"operation": "create", "child": child,
            "body": "블록으로 놀았어요", "date": "2027-01-05", "continuation": True}}], "done": True}
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=reply))
    q = "[TEST] 1월 5일로 바꿔 줘"
    history = {"recent": [{"question": "[TEST] 하늘 블록으로 놀았어요 기록"}]}
    offers = staff_ask.staff_offers(USER, q, date(2026, 12, 31), lambda *_: [], {}, conversation=history, roster=ROSTER)
    result = staff_ask.respond(q, lambda *_: [], {}, names=["하늘", "바다"], offers=offers, conversation=history, context_user=USER)
    assert "하늘" not in json.dumps(sent, ensure_ascii=False)
    assert result["actions"][0]["steps"][0]["body"]["child_id"] == "mine"
