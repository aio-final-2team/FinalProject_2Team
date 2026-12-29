"""[TEST] 다시 묻기: 번호마다 예·아니요·모름을 빠짐없이 받고, 이름과 겹치는 글자는 가려 보내요. 모델은 가짜예요."""

import json
from types import SimpleNamespace

import pytest

from agents import note_recheck
from agents.ask import About, Door
from agents.llm import ModelError


def judge(*replies, items=("한 문장", "두 문장")):
    sent = []

    def send(system, data):
        sent.append((system, data))
        reply = replies[min(len(sent), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply

    return note_recheck.judge("closed_day", items, {"note_day": "[TEST]"}, send), sent


def rows(*answers):
    return {"answers": [{"no": no, "answer": answer} for no, answer in enumerate(answers, 1)]}


def test_only_the_asked_question_is_sent_with_numbers():
    answers, [(system, data)] = judge(rows(True, None), items=[{"line": "준비물", "text": "물통"}, "두 문장"])
    assert answers == [True, None]
    assert "## 질문: closed_day" in system and "care_memo" not in system and "other_child" not in system and "JSON" in system
    assert data["sentences"] == [{"no": 1, "line": "준비물", "text": "물통"}, {"no": 2, "text": "두 문장"}]


def test_copied_line_in_number_and_shuffled_rows_are_read():
    reply = {"answers": [{"no": "2. 두 문장", "answer": True}, {"no": "1", "answer": False}]}
    assert judge(reply)[0] == [False, True]


@pytest.mark.parametrize("bad", [
    {}, [], {"answers": {}}, rows(True), rows(True, False, True), rows(True, "false"), rows(True, 0),
    {"answers": [{"no": 1, "answer": True}, {"no": 1, "answer": True}]}, {"answers": [{"no": 1, "answer": True}, {"no": 2}]},
    {"answers": [{"no": True, "answer": True}, {"no": 2, "answer": True}]}, {"answers": [None, None]}])
def test_broken_answer_is_asked_once_more_then_fails(bad):
    answers, sent = judge(bad, rows(False, False))
    assert answers == [False, False] and len(sent) == 2
    with pytest.raises(ModelError):
        judge(bad)


def test_answer_that_is_not_json_is_asked_once_more_through_the_real_door(monkeypatch):
    """모델 이음매가 아니라 바깥 통신만 가짜예요. JSON이 아닌 답을 받은 자리에서 다시 묻기까지 이어지는지 봐요."""
    texts, sent = ["[TEST] JSON이 아닌 글", json.dumps(rows(False))], []

    def create(**request):
        sent.append(request)
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content=texts[len(sent) - 1]))])

    monkeypatch.setattr("openai.OpenAI", lambda **_: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    door = Door("알림장 검사", About(("하늘",), ("가온",)))
    assert note_recheck.judge("other_child", ["[가림1]이 맑아요"], {"child": "가온"},
                              lambda system, data: door.json(system, json.dumps(data, ensure_ascii=False))) == [False]
    assert len(sent) == 2


def test_transport_failure_is_not_asked_again():
    with pytest.raises(ModelError):
        judge(ModelError("[TEST] 끊김"), rows(False, False))


def test_sentences_are_pieces_of_the_original():
    text = "눈이 와요~ 장갑을 껴요!\n\n12/18(금) 재롱잔치. 3.5km 걸음"
    pieces = note_recheck.sentences(text)
    assert pieces == ["눈이 와요~", "장갑을 껴요!", "12/18(금) 재롱잔치.", "3.5km 걸음"] and all(p in text for p in pieces)
    assert note_recheck.sentences(None) == []


def test_hidden_names_keep_own_name_and_number_each_name():
    hide = note_recheck.hide_names
    assert hide(["이하늘은 하늘이랑 놀았어요", "우리나라 지도", "블록"], ["하늘", "나라"], ("이하늘", None)) == [
        "이하늘은 [가림1]이랑 놀았어요", "우리[가림2] 지도", None]
    assert hide(["지우개"], [], ("지우",)) == [None]
    assert hide(["하늘이 왔어요"], ["하늘"], ("하늘",)) == ["[가림1]이 왔어요"]  # 이름이 같은 다른 아이가 있으면 가리는 쪽을 따른다
