"""선생님 기록 답변은 코드가 쓰고, AI는 기록 원문을 받지 않아요."""

import json
from datetime import timedelta
from types import SimpleNamespace
import re

import pytest

from app.core import staff_ask
from app.core.errors import ApiError


def test_care_answer_scopes_named_children_and_explains_other_class():
    requests = [
        {"type": "medication", "child_name": "하늘", "title": "약", "status": "received",
         "created_at": staff_ask.datetime.now(staff_ask.KST)},
        {"type": "pickup", "child_name": "새봄", "title": "할머니", "status": "received",
         "created_at": staff_ask.datetime.now(staff_ask.KST)},
    ]
    answer = staff_ask.care_answer(requests, {"mine": [], "other": True})
    assert "물어보신 아이는 지금 맡은 반에 없어요." in answer
    assert "요청은 없어요." not in answer

    answer = staff_ask.care_answer(requests, {"mine": ["하늘"], "other": True})
    assert "· 하늘 ·" in answer and "새봄" not in answer
    assert answer.endswith("물어보신 아이는 지금 맡은 반에 없어요. 다른 반 아이의 요청은 볼 수 없으니 담당 선생님께 확인해 주세요.")
    assert "오늘 남은 하원 요청은 없어요." in answer


def test_care_answer_is_short_and_tells_missed_days_apart():
    now = staff_ask.datetime.now(staff_ask.KST)
    row = lambda kind, name, days: {"type": kind, "child_name": name, "title": "[TEST] 부탁", "status": "received", "created_at": now,  # noqa: E731
                                    "care_date": now.date() + timedelta(days)}
    assert staff_ask.care_answer([]) == "오늘 남은 투약·하원 요청은 없어요."
    assert staff_ask.care_answer([], {"mine": [], "other": False}) == "오늘 남은 투약·하원 요청은 없어요."
    late = now.date() - timedelta(1)
    assert staff_ask.care_answer([row("pickup", "하늘", 0), row("medication", "새봄", -1), row("medication", "나무", 2)]) == (
        "하원 1건\n· 하늘 · “[TEST] 부탁” · 확인 전\n\n오늘 남은 투약 요청은 없어요.\n\n"
        f"날이 지났는데 완료하지 않은 투약 1건\n· {late.month}월 {late.day}일 · 새봄 · “[TEST] 부탁” · 확인 전\n\n"
        "날이 지난 요청은 아이 화면에서 완료할 수 있어요.\n\n앞으로 할 투약·하원 요청 1건은 아이 화면에서 볼 수 있어요.")


def test_allergy_answer_handles_rows_empty_access_and_names():
    answer = staff_ask.allergy_answer([
        {"child_name": "하늘", "notes": ["땅콩 알레르기"]},
        {"child_name": "새봄", "notes": ["우유 알레르기"]},
    ], {"mine": ["하늘"], "other": False})
    assert answer == "보호자가 확인한 알레르기 메모가 있는 아이는 1명이에요.\n· 하늘 · 땅콩 알레르기"
    assert "보호자가 확인한 알레르기 메모가 없어요." in staff_ask.allergy_answer([])
    assert staff_ask.allergy_answer(None) == "알레르기 메모는 담임 선생님만 볼 수 있어요."


def test_allergy_answer_for_other_class_child_does_not_imply_no_allergy():
    assert staff_ask.allergy_answer([], {"mine": [], "other": True}) == staff_ask.OTHER_ALLERGY_NOTE


def test_care_notes_follow_the_document_answer_and_skip_allergy_already_listed(monkeypatch):
    rows = [{"child_name": "하늘", "content": "땅콩 알레르기", "category": "알레르기", "agreed": True},
            {"child_name": "새봄", "content": "땅콩을 무서워해요", "category": None, "agreed": True}]
    seen = []
    monkeypatch.setattr(staff_ask.care_notes, "pick", lambda question, notes, **_: seen.append(notes) or list(range(len(notes))))

    def answer(*_args, **kwargs):
        for task in ("allergy", "child_notes"):
            kwargs["gather_tools"].call("open_task", {"task": task})
        kwargs["gather_tools"].call("documents", {"doc_type": "notice", "query": "준비물"})
        return {"evidence": [{"chunk_id": 1}], "conflict": False, "check_result": {"passed": True}, "no_evidence": False,
                "text": "앞치마 준비예요.", "rest": True, "unanswered": []}

    monkeypatch.setattr(staff_ask.graph, "draft_answer", answer)
    result = staff_ask.respond("질문", lambda *_: [], {1: {"title": "안내"}}, notes=lambda: rows,
                               allergies=lambda: [{"child_name": "하늘", "notes": ["땅콩 알레르기"]}])
    assert result["answer"].startswith("앞치마 준비예요.") and result["answer"].count("땅콩 알레르기") == 1
    assert result["answer"].endswith("보호자가 적어 준 챙길 것에서 찾았어요.\n· 새봄 · “땅콩을 무서워해요”")
    assert seen == [["땅콩을 무서워해요"]]
    assert "아래에 적은 것 말고 나머지는 자료에서 찾지 못했어요" in result["answer"]


def test_writer_and_checker_know_what_code_answers_below(monkeypatch):
    sent = []

    class Model:
        def json(self, system, user):
            payload = json.loads(user)
            if "tools" in payload:
                return {"calls": [{"tool": "documents", "args": {"doc_type": "notice", "query": "준비물"}}, *opened], "done": True}
            sent.append((system, payload))
            if "draft" in payload:
                return {"passed": True, "issues": [], "rest": False}
            return {"text": "앞치마예요.", "evidence": [{"chunk_id": 1, "quote": "앞치마"}], "no_evidence": False, "conflict": False}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_args, **_kwargs: Model())
    monkeypatch.setattr(staff_ask.care_notes, "pick", lambda question, notes, **_: [0])
    chunk = {"chunk_id": 1, "content": "준비물은 앞치마", "score": 1.0, "title": "안내"}
    rows = [{"child_name": "새봄", "content": "추위를 타요", "category": None, "agreed": True}]

    def ask():
        sent.clear()
        return staff_ask.respond("준비물이랑 추위 타는 아이", lambda *_: [chunk], {1: {"title": "안내"}}, Model(), Model(), notes=lambda: rows)["answer"]

    opened = [{"tool": "open_task", "args": {"task": "child_notes"}}]
    assert ask() == "앞치마예요.\n\n보호자가 적어 준 챙길 것에서 찾았어요.\n· 새봄 · “추위를 타요”"
    assert len(sent) == 2 and all("보호자가 적어 준 글에서" in payload["handled_by_server"] for _, payload in sent)
    assert "추위를 타요" not in json.dumps([payload for _, payload in sent], ensure_ascii=False)
    opened = []
    assert ask() == "앞치마예요." and not any("handled_by_server" in system + json.dumps(payload) for system, payload in sent)


def test_records_are_appended_after_documents_and_after_missing_or_conflict(monkeypatch):
    draft = {"tasks": ["allergy"], "evidence": [{"chunk_id": 1}], "conflict": False,
             "check_result": {"passed": True}, "no_evidence": False, "text": "앞치마 준비예요.", "rest": False}

    def answer(*_args, **kwargs):
        kwargs["gather_tools"].call("open_task", {"task": "allergy"})
        kwargs["gather_tools"].call("documents", {"doc_type": "notice", "query": "준비물"})
        draft["tasks"] = []
        return draft

    monkeypatch.setattr(staff_ask.graph, "draft_answer", answer)
    sources = {1: {"title": "안내"}}
    result = staff_ask.respond("질문", lambda *_: [], sources, allergies=lambda: [
        {"child_name": "하늘", "notes": ["땅콩 알레르기"]}], named={"mine": [], "other": False})
    assert result["answer"].startswith("앞치마 준비예요.\n\n보호자가 확인한 알레르기 메모가 있는 아이는 1명이에요.")
    assert result["evidence"] == [sources[1]]

    draft.update(evidence=[], no_evidence=True, text="", teacher_note="찾은 자료 없음")
    result = staff_ask.respond("질문", lambda *_: [], {}, allergies=lambda: [])
    assert staff_ask.NOT_FOUND not in result["answer"]
    assert "보호자가 확인한 알레르기 메모가 없어요." in result["answer"]

    draft.update(evidence=[{"chunk_id": 1}], conflict=True, no_evidence=False, text="자료가 달라요.",
                 conflict_text="자료별 안내예요.")
    result = staff_ask.respond("질문", lambda *_: [], sources, allergies=lambda: [])
    assert "보호자가 확인한 알레르기 메모가 없어요. 적지 않았을 수도 있으니 보호자께 한 번 더 확인해 주세요." in result["answer"]
    assert result["evidence"] == [sources[1]] and result["conflict"] is True


def test_attendance_and_care_card_text_remain_compatible(monkeypatch):
    draft = {"tasks": ["attendance"], "evidence": [], "conflict": False}
    def answer(*_args, **kwargs):
        kwargs["gather_tools"].call("open_task", {"task": "attendance"})
        return draft
    monkeypatch.setattr(staff_ask.graph, "draft_answer", answer)
    result = staff_ask.respond("질문", lambda *_: [], {})
    assert result["answer"] == "앱에 출석 기록이 없어서 오늘 몇 명이 오는지는 알 수 없어요."
    assert staff_ask.task_answer(["today"]) == "위의 '오늘 일정' 버튼에서 바로 볼 수 있어요."


def test_care_allergy_and_card_keep_all_selected_answers(monkeypatch):
    now = staff_ask.datetime.now(staff_ask.KST)
    row = {"type": "medication", "child_name": "하늘", "title": "약", "status": "received", "created_at": now}
    def answer(*_args, **kwargs):
        for task in ("care", "allergy", "left"):
            kwargs["gather_tools"].call("open_task", {"task": task})
        return {"tasks": kwargs["gather_tools"].tasks}
    monkeypatch.setattr(staff_ask.graph, "draft_answer", answer)
    result = staff_ask.respond("질문", lambda *_: [], {}, care=lambda: [row],
        allergies=lambda: [{"child_name": "하늘", "notes": ["땅콩 알레르기"]}], named={"mine": [], "other": False})
    assert "보호자가 확인한 알레르기 메모가 있는 아이는 1명이에요." in result["answer"]
    assert result["answer"].index("알레르기 메모") < result["answer"].index("아직 안 끝난 투약 1건도 있어요.")
    assert result["show_care_link"] is True
    assert result["task_keys"] == ["left"]
    assert result["display_answer"].endswith("‘오늘 케어’ 화면에서 확인해 주세요.")
    assert result["answer"].endswith("위의 '남은 업무' 버튼에서 바로 볼 수 있어요.")


def test_missing_document_adds_clear_context_after_record_and_model_failure_message(monkeypatch):
    draft = {"tasks": [], "evidence": [], "conflict": False, "no_evidence": True,
             "text": "", "check_result": {"passed": False}}
    def answer(*_args, **kwargs):
        kwargs["gather_tools"].call("open_task", {"task": "allergy"})
        return draft
    monkeypatch.setattr(staff_ask.graph, "draft_answer", answer)
    rows = lambda: [{"child_name": "하늘", "notes": ["땅콩 알레르기"]}]
    result = staff_ask.respond("질문", lambda *_: [], {}, allergies=rows)
    assert result["answer"].endswith("자료에서는 따로 찾은 내용이 없어요.")
    assert staff_ask.NOT_FOUND not in result["answer"]

    def failed(*_args, **kwargs):
        kwargs["gather_tools"].call("open_task", {"task": "allergy"})
        kwargs["writer"].failed = True
        return draft
    monkeypatch.setattr(staff_ask.graph, "draft_answer", failed)
    result = staff_ask.respond("질문", lambda *_: [], {}, allergies=rows)
    assert result["answer"].endswith("자료는 지금 확인하지 못했어요. 잠시 뒤 다시 물어봐 주세요.")


def test_failed_check_omits_empty_record_paragraph_and_keeps_note_last(monkeypatch):
    draft = {"tasks": [], "evidence": [{"chunk_id": 1}], "conflict": False, "no_evidence": False,
             "text": "앞치마예요.", "check_result": {"passed": False}, "rest": False}
    monkeypatch.setattr(staff_ask.graph, "draft_answer", lambda *_args, **_kwargs: draft)
    result = staff_ask.respond("질문", lambda *_: [], {1: {"title": "안내"}})
    assert result["answer"] == "앞치마예요.\n\n" + staff_ask.UNCHECKED_NOTE


def test_name_model_masks_personal_name_but_restores_a_real_place_name(monkeypatch):
    seen = []
    class Model:
        def __init__(self, role):
            self.role = role
        def json(self, system, user):
            seen.append(user)
            if self.role == "GATHER":
                return {"calls": [{"tool": "documents", "args": {"doc_type": "notice", "query": "캠프"}}], "done": True}
            if self.role == "CHECKER":
                return {"passed": True, "issues": []}
            marker = re.search(r"⟪아이\d+⟫", user)[0]
            return {"text": f"{marker} 캠프는 7월 1일이에요.",
                    "evidence": [{"chunk_id": 1, "quote": f"{marker} 캠프는 7월 1일이에요."}],
                    "no_evidence": False, "conflict": False}
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: Model(role))
    chunk = {"chunk_id": 1, "document_title": "안내", "location": "본문", "score": 1,
             "content": "여름 캠프는 7월 1일이에요."}
    result = staff_ask.respond("여름 캠프는 언제야?", lambda *_: [chunk],
        {1: {"title": "안내", "location": "본문"}}, names=["여름"])
    assert all("여름" not in text for text in seen)
    assert result["answer"] == "여름 캠프는 7월 1일이에요."


def test_care_and_other_card_reads_allergy_once_and_never_counts_other_class(monkeypatch):
    allergy_calls = []
    row = {"type": "medication", "child_name": "새봄", "title": "약", "status": "received",
           "created_at": staff_ask.datetime.now(staff_ask.KST)}
    def answer(*_args, **kwargs):
        for task in ("care", "allergy", "left"):
            kwargs["gather_tools"].call("open_task", {"task": task})
        return {"tasks": kwargs["gather_tools"].tasks}
    monkeypatch.setattr(staff_ask.graph, "draft_answer", answer)
    result = staff_ask.respond("질문", lambda *_: [], {}, care=lambda: [row],
        allergies=lambda: allergy_calls.append("called") or [], named={"mine": [], "other": True})
    assert not result.get("show_care_link")
    assert allergy_calls == ["called"]
    assert staff_ask.OTHER_CARE_NOTE in result["answer"]
    assert "투약 1건" not in result["answer"] and "새봄" not in result["answer"]


def test_checker_failure_never_returns_unchecked_document_answer(monkeypatch):
    draft = {"tasks": [], "evidence": [{"chunk_id": 1}], "conflict": False, "no_evidence": False,
             "text": "자료에 따르면 하늘이가 땅콩을 먹으면 안 돼요.", "check_result": {"passed": False}, "rest": False}
    def failed_without_record(*_args, **kwargs):
        kwargs["checker"].failed = True
        return draft
    rows = lambda: [{"child_name": "하늘", "notes": ["땅콩 알레르기"]}]

    monkeypatch.setattr(staff_ask.graph, "draft_answer", failed_without_record)
    with pytest.raises(ApiError) as error:
        staff_ask.respond("질문", lambda *_: [], {1: {"title": "안내"}})
    assert error.value.status == 503

    def failed_with_record(*_args, **kwargs):
        kwargs["gather_tools"].call("open_task", {"task": "allergy"})
        kwargs["checker"].failed = True
        return draft
    monkeypatch.setattr(staff_ask.graph, "draft_answer", failed_with_record)
    result = staff_ask.respond("질문", lambda *_: [], {1: {"title": "안내"}}, allergies=rows)
    assert "자료에 따르면" not in result["answer"]
    assert "땅콩 알레르기" in result["answer"]
    assert result["answer"].endswith("자료는 지금 확인하지 못했어요. 잠시 뒤 다시 물어봐 주세요.")
    assert result["evidence"] == []
