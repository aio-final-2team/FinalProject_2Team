"""표의 모든 카드가 실제 제품 모델 입력과 맞는지 확인한다."""

import json
from datetime import date, datetime
from pathlib import Path

from agents import consultations, situation
from agents.ask import NO_PERSON, SITES
from agents.dates import date_facts
from agents.graphs import answer, daily_note
from agents.graphs.gather import gather
from agents.situation import CARDS, NO_CARD, pick
from app.core import staff_ask
from app.modules.documents import answer as answer_api
from app.modules.requests import supervisor


TODAY = date(2026, 12, 23)
EVENT = date(2026, 12, 22)
EXPECTED_CARDS = {
    "classify_care": {"today": "required", "event_day": "required", "role": "required", "child": "required", "classroom": "never", "age_group": "never"},
    "classify": {"today": "required", "event_day": "required", "role": "required", "child": "required", "classroom": "required", "age_group": "required"},
    "answer": {"today": "required", "event_day": "required", "role": "required", "child": "required", "classroom": "required", "age_group": "required"},
    "staff": {"today": "required", "event_day": "optional", "role": "required", "child": "never", "classroom": "never", "age_group": "never"},
    "note": {"today": "required", "event_day": "required", "role": "never", "child": "required", "classroom": "required", "age_group": "required"},
    "consultation": {"today": "required", "event_day": "required", "role": "never", "child": "required", "classroom": "required", "age_group": "required"},
}


class Recorder:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def json(self, system, user):
        self.calls.append((system, json.loads(user)))
        return self.result


class FixedNow(datetime):
    """오늘을 따로 넘기지 않는 길(교직원 질문·알림장)도 시험을 돌린 날과 상관없이 같은 날로 읽게 해요."""

    @classmethod
    def now(cls, tz=None):
        return cls(TODAY.year, TODAY.month, TODAY.day, 12, tzinfo=tz)


class Toolbox:
    def specs(self):
        return [{"name": "documents", "description": "안내", "args": {}}]

    def call(self, *_):
        return [{"chunk_id": 1, "content": "햇님반 안내", "score": 1.0,
                 "document_title": "안내", "location": "1쪽", "effective_from": str(EVENT)}]


def _context(who):
    return {
        "today": "2026-12-23",
        "event_day": "2026-12-22",
        "role": "학부모",
        "child": "새봄",
        "classroom": "햇님반",
        "age_group": "만 5세",
    }[who]


def _check_card(kind, system, user):
    markers = {
        "today": "- 오늘: 2026-12-23",
        "event_day": "2026-12-22",
        "role": "- 질문한 사람: 학부모",
        "child": "- 이 요청의 아이: 새봄",
        "classroom": "- 이 아이의 반: 햇님반",
        "age_group": "- 이 아이의 나이: 만 5세",
    }
    if kind == "staff":
        markers["role"] = "- 질문한 사람: 교직원"
    for field, status in CARDS[kind].items():
        if status == "required":
            assert markers[field] in system, (kind, field, system)
        elif status == "never":
            assert markers[field] not in system, (kind, field, system)
    assert "{today}" not in system + json.dumps(user, ensure_ascii=False, default=str)


def test_card_table_and_every_model_file_have_a_declared_ai():
    assert CARDS == EXPECTED_CARDS
    assert all(set(card) == {"today", "event_day", "role", "child", "classroom", "age_group"}
               for card in CARDS.values())
    assert all(value in {"required", "optional", "never"} for card in CARDS.values() for value in card.values())
    assert set(NO_CARD) == {"activity_photos", "tone_memory", "care_read", "consultation_time", "dictation",
                            "out_of_scope", "assignment", "missed_summary", "consult_changes", "answer_score", "memory", "care_notes",
                            "refusal", "day_close", "menu_allergy", "menu_book", "doc_compare", "audience_proposal", "supplies_text", "note_recheck", "parent_ask"}
    assert all(isinstance(reason, str) and reason for reason in NO_CARD.values())
    root = Path(__file__).resolve().parents[2]
    model_files = {path.relative_to(root).as_posix() for base in (root / "agents", root / "apps/api/app")
                   for path in base.rglob("*.py") if "agents/compare/" not in path.relative_to(root).as_posix()
                   and "OpenAIModel(" in path.read_text(encoding="utf-8")}
    # 글을 보내는 AI는 ask.py를 지나요. 쪽 옮기기는 45초/생각 정도를 한 부름에만 주는 모델을 만들어요.
    assert model_files == {"agents/ask.py", "agents/page_read.py"}
    assert all(site.card in CARDS or site.card in NO_CARD for site in SITES.values())


def test_missing_required_fields_are_written_as_unknown():
    """꼭 받는 칸을 못 읽었을 때 줄이 조용히 사라지면 AI가 모른다는 것도 몰라요."""
    for payload in ({}, {"classroom": {}}, {"classroom": {"name": None, "age_group": None}}):
        system = daily_note.note_common(str(EVENT), daily_note._who(payload, {"display_name": "새봄"}))
        assert "- 이 아이의 반: 모름" in system and "- 이 아이의 나이: 모름" in system
    for kind, card in CARDS.items():
        picked = pick(kind, {"child": "새봄", "classroom": "햇님반"})
        for key in ("role", "child", "classroom", "age_group"):
            assert (key in picked) == (card[key] == "required"), (kind, key)
    assert pick("consultation", None) == {"child": None, "classroom": None, "age_group": None}


def test_actual_product_calls_send_the_card_for_each_ai(monkeypatch):
    who = {"today": TODAY, "role": "학부모", "child": "새봄", "classroom": "햇님반", "age_group": 5}
    systems = {}
    for module in (situation, answer, daily_note):
        monkeypatch.setattr(module, "datetime", FixedNow)

    # classify_care은 분류 진입점에서 반·나이를 걸러낸다.
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fixture")
    care_model, classify_model = Recorder({}), Recorder({})
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_: care_model)
    monkeypatch.setattr(supervisor, "about", lambda *_: NO_PERSON)
    monkeypatch.setattr(answer_api, "request_who", lambda _: who)
    monkeypatch.setattr(answer_api, "asked_on", lambda _: EVENT)
    supervisor.classify_scoped({"type": "pickup", "child_id": "c"}, "귀가 요청")
    supervisor.classify_request("inquiry", "질문", classify_model, EVENT, who)
    systems["classify_care"] = care_model.calls[-1]
    systems["classify"] = classify_model.calls[-1]

    # 문의 자료 찾기, 쓰기, 검사는 실제 각 모델 함수를 통과한다.
    gather_model = Recorder({"calls": [], "done": True})
    gather("질문", Toolbox(), gather_model, today=EVENT, who=who)
    systems["answer_gather"] = gather_model.calls[-1]
    chunk = Toolbox().call("documents", {})[0]
    writer = Recorder({"text": "안내예요.", "evidence": [{"chunk_id": 1, "quote": "햇님반 안내"}],
                       "no_evidence": False, "conflict": False})
    checker = Recorder({"passed": True, "issues": []})
    answer.write_answer("질문", [chunk], writer, checker, today=EVENT, who=who)
    systems["answer_writer"] = writer.calls[-1]
    systems["answer_checker"] = checker.calls[-1]

    # staff_ask.respond가 내부적으로 호출하는 검색·쓰기·검사 모델을 모두 기록한다.
    staff_gather = Recorder({"calls": [{"tool": "documents", "args": {"doc_type": "notice", "query": "안내"}}],
                             "done": True})
    staff_writer = Recorder({"text": "안내예요.", "evidence": [{"chunk_id": 1, "quote": "햇님반 안내"}],
                             "no_evidence": False, "conflict": False})
    staff_checker = Recorder({"passed": True, "issues": []})
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_: staff_gather)
    staff_ask.respond("질문", lambda *_: [chunk], {1: chunk}, staff_writer, staff_checker)
    systems["staff_gather"] = staff_gather.calls[-1]
    systems["staff_writer"] = staff_writer.calls[-1]
    systems["staff_checker"] = staff_checker.calls[-1]

    # 알림장 자료 찾기·쓰기·검사 모두 실제 draft_daily_notes 경로로 기록한다.
    class NoteToolbox:
        def specs(self):
            return [{"name": "child_notes", "description": "메모", "args": {}}]

        def call(self, *_):
            return []

    note_gather = Recorder({"calls": [], "done": True})
    note_writer = Recorder({"child": "햇님과 바다가 놀이했어요.", "requests": []})
    note_checker = Recorder({"checks": []})
    note_payload = {"input_id": "i", "note_date": str(EVENT), "classroom": {"id": "PRIVATE-ID", "name": "햇님반", "age_group": 5},
                    "activities": "블록 놀이", "supplies": "없음", "menu": None,
                    "children": [{"child_id": "c", "display_name": "새봄", "memo": "햇님과 바다가 함께 놀이" , "requests": []}],
                    "roster_names": ["새봄", "햇님", "바다"], "mask_names": ["새봄", "햇님", "바다"]}
    monkeypatch.setenv("NOTE_GATHER", "true")
    daily_note.draft_daily_notes(note_payload, note_writer, note_checker, workers=1,
                                 toolbox_for=lambda _: NoteToolbox(), gather_model=note_gather)
    systems["note_gather"] = note_gather.calls[-1]
    systems["note_writer"] = note_writer.calls[-1]
    systems["note_checker"] = note_checker.calls[0]
    # 검사 뒤의 다시 보기는 의심 문장과 질문에 필요한 사실만 받는다(NO_CARD의 note_recheck).
    assert len(note_checker.calls) > 1
    for system, user in note_checker.calls[1:]:
        assert user.keys() == {"facts", "sentences"} and user["facts"] == {"child": "새봄"}
        assert "- 이 아이의 반:" not in system and "바다" not in json.dumps(user, ensure_ascii=False)

    consult_model = Recorder({"summary": "상담 내용", "parent_concerns": [], "agreed_actions": [],
                              "sensitive_mentions": [], "follow_up_date": None})
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_: consult_model)
    consultations.summarize("대화", stub=False, day=EVENT, who=who)
    systems["consultation"] = consult_model.calls[-1]

    # AI 이름에 따라 필수·제외 칸을 표에서 읽어 실제 나간 system+user를 검사한다.
    for name, (system, user) in systems.items():
        kind = ("answer" if name.startswith("answer_") else
                "staff" if name.startswith("staff_") else
                "note" if name.startswith("note_") else name)
        _check_card(kind, system, user)
    assert "## 알림장" in systems["note_writer"][0] and "## 알림장" in systems["note_checker"][0]
    note_context = [line for line in systems["note_writer"][0].splitlines() if line.startswith("- ") and
                    ("오늘:" in line or "알림장 날짜:" in line or "이 요청의 아이:" in line or "이 아이의 반:" in line or "이 아이의 나이:" in line)]
    checker_context = [line for line in systems["note_checker"][0].splitlines() if line.startswith("- ") and
                       ("오늘:" in line or "알림장 날짜:" in line or "이 요청의 아이:" in line or "이 아이의 반:" in line or "이 아이의 나이:" in line)]
    assert note_context == checker_context
    assert "- 글이 온 날:" not in systems["consultation"][0]
    assert "- 상담한 날: 2026-12-22(화)" in systems["consultation"][0]
    sent_note = systems["note_writer"][1]
    assert sent_note["classroom"] == "햇님반" and "PRIVATE-ID" not in json.dumps(sent_note)
    assert "햇님" not in sent_note["child_memo"] and "바다" not in sent_note["child_memo"]
    assert "햇님반" in systems["note_writer"][0]


def test_other_child_named_like_the_classroom_is_masked_in_notes_and_summaries(monkeypatch):
    payload = {"classroom": {"name": "바다", "age_group": 5}, "mask_names": ["새봄", "바다"]}
    note = Recorder({"checks": []})
    daily_note._ChildModel(note, payload, {"display_name": "새봄"}).ask("반: 바다", {"memo": "바다가 새봄을 도왔어요"})
    summary = Recorder({})
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_: summary)
    consultations.summarize("바다가 새봄을 도왔어요", stub=False, day=EVENT, names=["바다"],
                            who={"child": "새봄", "classroom": "바다", "age_group": 5})
    for system, user in (note.calls[0], summary.calls[0]):
        sent = system + json.dumps(user, ensure_ascii=False)
        assert "바다" not in sent and "새봄" in sent


def test_date_facts_cover_past_explicit_and_ambiguous_dates():
    today = date(2026, 12, 23)
    facts = date_facts("2026-12-23", "11월 30일 마감, 11/30 제출, 11/30까지, 12/23일 행사, 1/4 예정",
                       ["12/1까지 내 주세요"], "", "", today=today)
    assert any("11월 30일" in fact and "2026-11-30(월)" in fact for fact in facts)
    assert any("'11/30'이 날짜라면" in fact for fact in facts)
    assert any("적힌 날짜 '11/30'" in fact and "날짜라면" not in fact and "오늘(" in fact for fact in facts)
    assert any("12/1" in fact for fact in facts)
    assert not any("12/23" in fact or "1/4" in fact for fact in facts)
    june = date_facts("2026-06-20", "1/2 먹음", [], "", "", today=date(2026, 6, 20))
    assert any("'1/2'이 날짜라면" in fact for fact in june)
    assert date_facts("2026-12-23", "11/30까지", [], "", "") == []
