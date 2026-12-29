"""선생님 AI 질문은 현재 반의 확인된 알레르기 메모만 코드로 답해요."""

import json

import pytest
from sqlalchemy import text

from app.core import staff_ask, users
from app.core.db import transaction
from app.mock import seed
from app.modules.documents.staff_ask import ask


class AllergyToolModel:
    calls = []

    def json(self, system, user):
        self.calls.append(system + "\n" + user)
        payload = json.loads(user)
        assert "tools" in payload
        return {"calls": [{"tool": "open_task", "args": {"task": "allergy"}}], "done": True}


class CareToolModel:
    calls = []

    def json(self, system, user):
        self.calls.append(system + "\n" + user)
        return {"calls": [{"tool": "open_task", "args": {"task": "care"}}], "done": True}


def add_note(child, content, status="confirmed", owner=seed.TEACHER):
    with transaction() as connection:
        connection.execute(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,confirm_status,structured)
            VALUES (:org,:owner,:child,'care_note',:content,:status,'{"category":"알레르기"}')"""),
            {"org": seed.ORG, "owner": owner, "child": child, "content": content, "status": status})


def test_teacher_sees_only_confirmed_allergy_notes_in_current_class(seeded_db, monkeypatch):
    add_note(seed.CHILD, "땅콩 알레르기")
    add_note(seed.CHILD, "우유 알레르기", "pending")
    add_note(seed.CHILD_OTHER, "호두 알레르기")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_args, **_kwargs: AllergyToolModel())
    AllergyToolModel.calls = []

    result = ask(users.get_user(seed.TEACHER), "알레르기 메모", AllergyToolModel(), AllergyToolModel())

    assert result["answer"] == "보호자가 확인한 알레르기 메모가 있는 아이는 1명이에요.\n· 하늘 · 땅콩 알레르기"
    assert "우유 알레르기" not in result["answer"] and "호두 알레르기" not in result["answer"]
    assert all("하늘" not in call and "땅콩 알레르기" not in call for call in AllergyToolModel.calls)


def test_teacher_with_ended_assignment_cannot_see_old_class_notes(seeded_db, monkeypatch):
    add_note(seed.CHILD, "땅콩 알레르기")
    with transaction() as connection:
        connection.execute(text("UPDATE classroom_staff SET valid_to=CURRENT_DATE-1 WHERE user_id=:user"),
                           {"user": seed.TEACHER})
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_args, **_kwargs: AllergyToolModel())
    AllergyToolModel.calls = []

    result = ask(users.get_user(seed.TEACHER), "알레르기 메모", AllergyToolModel(), AllergyToolModel())

    assert "하늘" not in result["answer"] and "땅콩 알레르기" not in result["answer"]
    assert "보호자가 확인한 알레르기 메모가 없어요." in result["answer"]


def test_director_never_receives_allergy_memory_in_answer(seeded_db, monkeypatch):
    add_note(seed.CHILD, "땅콩 알레르기")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_args, **_kwargs: AllergyToolModel())
    AllergyToolModel.calls = []

    result = ask(users.get_user(seed.DIRECTOR), "알레르기 메모", AllergyToolModel(), AllergyToolModel())

    assert result["answer"] == "알레르기 메모는 담임 선생님만 볼 수 있어요."
    assert all("하늘" not in call and "땅콩 알레르기" not in call for call in AllergyToolModel.calls)


class NotesModel:
    """[TEST] 도구는 챙길 것을 고르고, 글 고르기는 정해 둔 낱말이 든 번호를 답해요."""
    calls, word, reply = [], "", None

    def json(self, system, user):
        payload = json.loads(user)
        if "tools" in payload:
            return {"calls": [{"tool": "open_task", "args": {"task": "child_notes"}}], "done": True}
        self.calls.append(payload)
        return self.reply or {"notes": [{"no": row["no"], "when": "", "fits": self.word in row["note"]} for row in payload["notes"]]}


def ask_notes(monkeypatch, question, word, who=seed.TEACHER, reply=None):
    NotesModel.calls, NotesModel.word, NotesModel.reply = [], word, reply
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_args, **_kwargs: NotesModel())
    return ask(users.get_user(who), question, NotesModel(), NotesModel())["answer"]


def clear_notes():
    with transaction() as connection:
        connection.execute(text("DELETE FROM memories WHERE kind='care_note'"))


def test_teacher_finds_care_notes_with_names_added_by_code(seeded_db, monkeypatch):
    clear_notes()
    add_note(seed.CHILD, "하늘이는 우유 대신 두유를 주세요.", owner=seed.PARENT)
    add_note(seed.demo_id("503"), "노을이도 두유가 좋아요.", owner=seed.PARENT_OTHER)
    add_note(seed.CHILD, "두유 확인 전 글", "pending", owner=seed.PARENT)
    add_note(seed.CHILD, "두유 거절한 글", "discarded", owner=seed.PARENT)
    add_note(seed.CHILD_OTHER, "바다는 두유를 마셔요.", owner=seed.PARENT_OTHER)
    answer = ask_notes(monkeypatch, "두유 마시는 아이 있어?", "두유")
    assert answer == ("보호자가 적어 준 챙길 것에서 찾았어요.\n· 노을 · “노을이도 두유가 좋아요.”\n"
                      "· 하늘 · “하늘이는 우유 대신 두유를 주세요.”")
    [sent] = NotesModel.calls
    assert [row["note"] for row in sent["notes"]] == ["○○이도 두유가 좋아요.", "○○이는 우유 대신 두유를 주세요."]
    assert ask_notes(monkeypatch, "안경 쓰는 아이 있어?", "안경") == staff_ask.NO_NOTE
    assert ask_notes(monkeypatch, "두유 마시는 아이 있어?", "두유", reply={"notes": [{"no": 9, "fits": True}]}) == staff_ask.NOTES_FAILED
    assert "두유" not in ask_notes(monkeypatch, "두유 마시는 아이 있어?", "두유", who=seed.TEACHER_AIDE)
    assert NotesModel.calls == []


@pytest.mark.parametrize("who, looked", [(seed.TEACHER, 1), (seed.DIRECTOR, 0)])
def test_notes_are_searched_when_the_tool_model_looked_nowhere(seeded_db, monkeypatch, who, looked):
    class Idle(NotesModel):
        def json(self, system, user):
            return {"calls": [], "done": True} if "tools" in json.loads(user) else super().json(system, user)

    clear_notes()
    add_note(seed.CHILD, "우유 대신 두유를 주세요.", owner=seed.PARENT)
    NotesModel.calls, NotesModel.word, NotesModel.reply = [], "안경", None
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_args, **_kwargs: Idle())
    monkeypatch.setattr(staff_ask.graph, "write_answer", lambda *_args, **_kwargs: {
        "text": "", "evidence": [], "no_evidence": True, "conflict": False, "check_result": {"passed": False}})
    answer = ask(users.get_user(who), "안경 쓰는 아이 있어?", Idle(), Idle())["answer"]
    assert len(NotesModel.calls) == looked and (staff_ask.NO_NOTE in answer) is bool(looked)


def test_named_question_searches_only_that_child(seeded_db, monkeypatch):
    clear_notes()
    add_note(seed.CHILD, "우유 대신 두유를 주세요.", owner=seed.PARENT)
    add_note(seed.demo_id("503"), "두유가 좋아요.", owner=seed.PARENT_OTHER)
    answer = ask_notes(monkeypatch, "하늘이 챙길 것 뭐 있어?", "")
    assert "· 하늘 ·" in answer and "노을" not in answer
    assert [row["note"] for row in NotesModel.calls[0]["notes"]] == ["우유 대신 두유를 주세요."] and NotesModel.calls[0]["one_child"] is True
    assert ask_notes(monkeypatch, "바다 챙길 것 뭐 있어?", "") == staff_ask.OTHER_ALLERGY_NOTE and NotesModel.calls == []


def test_notes_without_current_consent_are_not_sent_but_are_counted(seeded_db, monkeypatch):
    clear_notes()
    add_note(seed.CHILD, "우유 대신 두유를 주세요.", owner=seed.PARENT)
    with transaction() as connection:
        connection.execute(text("DELETE FROM user_consents WHERE user_id=:user AND item='child_health'"), {"user": seed.PARENT})
    answer = ask_notes(monkeypatch, "두유 마시는 아이 있어?", "두유")
    assert NotesModel.calls == [] and "두유" not in answer
    assert "글 1건은 찾아보지 못했어요" in answer


def test_other_class_child_medication_question_discloses_no_record_or_name_to_ai(seeded_db, monkeypatch):
    with transaction() as connection:
        connection.execute(text("""INSERT INTO requests(org_id,classroom_id,child_id,requester_id,
            client_request_id,type,body,title) VALUES (:org,:class,:child,:parent,:key,'medication',:body,:title)"""),
            {"org": seed.ORG, "class": seed.CLASS_SUN, "child": seed.CHILD_OTHER, "parent": seed.PARENT_OTHER,
             "key": "[TEST]staff-ask-other-medication", "body": "[TEST] 호두 알레르기 약을 점심에 먹여 주세요.",
             "title": "[TEST] 약 요청 내용"})
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_args, **_kwargs: CareToolModel())
    CareToolModel.calls = []

    result = ask(users.get_user(seed.TEACHER), "바다 약", CareToolModel(), CareToolModel())

    assert result["answer"] == "물어보신 아이는 지금 맡은 반에 없어요. 다른 반 아이의 요청은 볼 수 없으니 담당 선생님께 확인해 주세요."
    assert "약 요청 내용" not in result["answer"] and "호두 알레르기" not in result["answer"]
    assert all("바다" not in call and "호두 알레르기" not in call for call in CareToolModel.calls)
