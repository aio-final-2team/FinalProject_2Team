"""[TEST] 준비물 쓰기: 다듬은 글은 원문의 사실을 지키고, 실패하면 원문이 그대로 남아요. 모델은 가짜예요."""

import json

import pytest

from agents import ask as door, supplies
from agents.ask import NO_PERSON
from agents.llm import ModelError
from app.modules.daily_notes import runner


class Fake:
    def __init__(self, reply):
        self.reply, self.sent = reply, []

    def json(self, system, user):
        data = json.loads(user)
        self.sent.append(data)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply(data) if callable(self.reply) else self.reply


def line(value, kind="teacher_input"):
    return dict(key="supplies", label="준비물", value=value, source=dict(type=kind))


@pytest.fixture
def model(monkeypatch):
    def use(reply):
        fake = Fake(reply)
        monkeypatch.setattr(supplies, "ask", lambda *args, model=None: door.ask(*args, model=fake))
        return fake
    return use


PAYLOAD = {"mask_names": ["노을", "하늘"], "classroom": {"name": "별빛반"}}


def test_teacher_line_becomes_a_sentence():
    fake = Fake({"text": "내일 체육복을 보내 주세요."})
    assert supplies.polish("teacher_input", "내일 체육복", NO_PERSON, model=fake) == "내일 체육복을 보내 주세요."
    assert fake.sent == [{"kind": "teacher_input", "text": "내일 체육복"}]


@pytest.mark.parametrize("reply", [
    {"text": "수건 3장을 보내 주세요."},  # 원문에 없는 수량
    {"text": "수건을 보내 주세요."},  # 원문의 수량을 뺌
    {"text": "수건 2장, 컵 2개를 보내 주세요."},  # 원문의 숫자를 한 번 더 붙임
    {"text": ""}, {}, ["text"],
])
def test_teacher_line_that_changes_facts_is_refused(reply):
    with pytest.raises(ValueError):
        supplies.polish("teacher_input", "수건 2장", NO_PERSON, model=Fake(reply))


def test_document_keeps_only_what_to_bring():
    text = "12/26(금) 발표회\n빨간 양말을 신겨 보내 주세요.\n오전 10시 강당"
    # 행사 시각처럼 챙길 것과 상관없는 숫자는 빠져도 돼요.
    assert supplies.polish("document", text, NO_PERSON, model=Fake(
        {"needed": True, "text": "12/26(금) 발표회에 빨간 양말을 신겨 보내 주세요."})) == "12/26(금) 발표회에 빨간 양말을 신겨 보내 주세요."
    assert supplies.polish("document", text, NO_PERSON, model=Fake({"needed": False, "text": ""})) is None
    for reply in ({"needed": True, "text": "12/27(토) 빨간 양말"}, {"needed": True, "text": ""}, {"text": "양말"}):
        with pytest.raises(ValueError):
            supplies.polish("document", text, NO_PERSON, model=Fake(reply))


def test_one_call_per_line_and_names_are_masked(model):
    fake = model(lambda data: {"text": data["text"].replace("○○", "") + " 보내 주세요."})
    first = line("노을이와 같이 쓸 물통")
    table, unpolished = runner._supplies_text([first, dict(first), line("12/26(금) 양말", "document")], PAYLOAD)
    assert len(fake.sent) == 2 and "노을" not in str(fake.sent) and "별빛반" not in str(fake.sent)
    assert set(table) == {first["value"]} and unpolished == {"12/26(금) 양말"}


@pytest.mark.parametrize("reply", [ModelError("[TEST] 끊김"), TimeoutError("[TEST]"), {}, {"text": " "},
                                   lambda data: {"text": data["text"] + " 1개"}])
def test_failure_keeps_teacher_words_and_asks_teacher_for_documents(model, reply):
    model(reply)
    teacher, notice = line("내일 실내화"), line("12/26(금) 발표회\n빨간 양말", "document")
    lines, checks = runner._polished([teacher, notice], runner._supplies_text([teacher, notice], PAYLOAD))
    assert lines == [teacher, notice]
    assert [(c["item_key"], c["kind"], c["sentence"]) for c in checks] == [("supplies", "check_failed", notice["value"])]


def test_changed_original_is_saved_as_written():
    polished = ({"내일 실내화": "내일 실내화를 보내 주세요.", "1/5(월) 행사": None}, set())
    lines, checks = runner._polished([line("내일 실내화"), line("1/5(월) 행사", "document"), line("내일 운동화")], polished)
    assert [l["value"] for l in lines] == ["내일 실내화를 보내 주세요.", "내일 운동화"] and checks == []
    assert all(l["source"]["type"] == "teacher_input" for l in lines)

