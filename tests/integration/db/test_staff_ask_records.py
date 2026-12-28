"""선생님 AI 질문은 현재 반의 확인된 알레르기 메모만 코드로 답해요."""

import json

from sqlalchemy import text

from app.core import users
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


def add_note(child, content, status="confirmed"):
    with transaction() as connection:
        connection.execute(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,confirm_status,structured)
            VALUES (:org,:owner,:child,'care_note',:content,:status,'{"category":"알레르기"}')"""),
            {"org": seed.ORG, "owner": seed.TEACHER, "child": child, "content": content, "status": status})


def test_teacher_sees_only_confirmed_allergy_notes_in_current_class(seeded_db, monkeypatch):
    add_note(seed.CHILD, "땅콩 알레르기")
    add_note(seed.CHILD, "우유 알레르기", "pending")
    add_note(seed.CHILD_OTHER, "호두 알레르기")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_args, **_kwargs: AllergyToolModel())
    AllergyToolModel.calls = []

    result = ask(users.get_user(seed.TEACHER), "알레르기 메모", AllergyToolModel(), AllergyToolModel())

    assert result["answer"] == "보호자가 확인한 알레르기 메모가 있는 아이는 1명이에요.\n· 하늘 · 땅콩 알레르기\n맡은 반의 기록만 보여요."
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
