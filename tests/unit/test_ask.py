"""[TEST] AI를 부르는 한 입구가 빠짐없이 하는 일을 봐요. 실제 모델은 부르지 않아요."""

import json

import pytest

from agents import ask as entry
from agents.ask import MASKED, NO_PERSON, SITES, About, Door, ask
from app.core import db


class Outside:
    def __init__(self, answer=None):
        self.sent, self.answer = [], answer or {}

    def json(self, system, user):
        self.sent.append((system, user))
        return self.answer(json.loads(user)) if callable(self.answer) else self.answer


def test_names_and_contacts_are_hidden_and_names_come_back():
    model = Outside(lambda data: dict(text=data["body"]))
    about = About(["노을"], ("하늘", "햇님반"))
    result = ask("상담 요약", "햇님반 하늘이 일이다.", dict(body="하늘이가 노을이와 놀았어요. 010-1234-5678"), about, model=model)
    system, user = model.sent[0]
    assert "노을" not in user and "010-1234-5678" not in user and "하늘" in user and "햇님반" in system
    assert result == dict(text="하늘이가 노을이와 놀았어요. [전화번호]")


def test_a_classroom_named_like_another_child_is_hidden():
    assert About(["바다"], ("하늘", "바다", None)).protected == ("하늘",)


@pytest.mark.parametrize("site", ["자료 찾기", "답 쓰기", "답 검사"])
def test_answers_keep_the_contact_written_in_a_notice(site):
    """원 안내문에 적힌 문의처는 보호자에게 알려 줄 답이라 그대로 둬요."""
    model = Outside()
    ask(site, "", dict(chunks=[dict(content="문의 010-1234-5678")]), NO_PERSON, model=model)
    assert "010-1234-5678" in model.sent[0][1]


def test_text_without_anything_to_hide_is_sent_as_is():
    model = Outside()
    text = '{"id":"11111111-1111-1111-1111-111111111111",  "body":"안녕"}'
    Door("말투 기억", MASKED, model=model).json("지시", text)
    assert model.sent == [("지시", text)]


def test_calling_without_saying_whose_matter_it_is_stops():
    model = Outside()
    with pytest.raises(ValueError, match="누구 일인지"):
        Door("답 쓰기", model=model).json("", "{}")
    assert not model.sent


def test_calling_while_holding_the_database_stops(monkeypatch, caplog):
    class Engine:
        def begin(self):
            from contextlib import nullcontext
            return nullcontext("연결")

    monkeypatch.setattr(db, "get_engine", Engine)
    monkeypatch.delenv("APP_ENV", raising=False)
    model = Outside()
    with db.transaction():
        with pytest.raises(RuntimeError, match="DB 연결을 쥔 채"):
            ask("답 쓰기", "", {}, NO_PERSON, model=model)
        assert not model.sent
        # 운영에서는 하던 일을 멈추지 않고 기록만 남겨요.
        monkeypatch.setenv("APP_ENV", "production")
        ask("답 쓰기", "", {}, NO_PERSON, model=model)
    assert len(model.sent) == 1 and "ai_call_holding_connection site=답 쓰기" in caplog.text
    monkeypatch.delenv("APP_ENV")
    ask("답 쓰기", "", {}, NO_PERSON, model=model)  # 연결을 돌려준 뒤에는 불러요
    assert len(model.sent) == 2


def test_the_table_decides_model_time_limit_and_retry(monkeypatch):
    made = []

    def outside(role, **options):
        made.append((role, options))
        return Outside()

    monkeypatch.setattr(entry, "OpenAIModel", outside)
    for site in SITES:
        ask(site, "", {}, NO_PERSON)
    once = {"retry_delays": ()}
    assert dict(zip(SITES, made, strict=True))["상담 희망 시간"] == ("SUPERVISOR", {"timeout": 8.0, **once})
    assert {site for site, (_, options) in zip(SITES, made, strict=True) if options == once} == {
        "투약·귀가 읽기", "권한 밖 안내 쓰기", "권한 밖 안내 검사", "놓친 얘기", "품질 채점", "기억 안전 확인", "돌봄 메모 분류"}
    made.clear()
    Door("투약·귀가 읽기", NO_PERSON, retry=True).json("", "{}")
    assert made == [("SUPERVISOR", {})]


def test_one_outside_model_is_shared_between_children(monkeypatch):
    made = []
    monkeypatch.setattr(entry, "OpenAIModel", lambda role: made.append(role) or Outside())
    writer = Door("알림장 쓰기")
    for name in ("하늘", "바다"):
        writer.scoped(About([name])).json("", "{}")
    assert made == ["DOCUMENT"]
