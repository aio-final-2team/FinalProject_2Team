"""문의 답변의 상황 카드가 찾기·쓰기·검사에 같은 범위와 날짜를 줘요."""

import json
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from agents.graphs import answer
from agents.graphs.gather import gather
from agents.ask import NO_PERSON
from agents.guardrails.child_names import NameModel
from app.modules.documents.answer import protected_names
from app.core.schedule import KST


ASKED = date(2026, 12, 22)
TODAY = date(2026, 12, 23)
WHO = {"role": "학부모", "child": "새봄이", "classroom": "햇님반", "age_group": 5, "today": TODAY}
CHUNK = {"chunk_id": 9, "content": "햇님반 안내예요.", "score": 1.0,
         "document_title": "[TEST] 반 안내", "location": "1쪽", "effective_from": str(ASKED)}
SITUATION = Path(answer.PROMPTS) / "situation.md"


class Model:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def json(self, system, user):
        self.calls.append((system, json.loads(user)))
        return self.result


class Box:
    def specs(self):
        return [{"name": "documents", "description": "자료", "args": {}}]

    def call(self, name, args):
        return [CHUNK]


def test_common_separates_today_from_day_the_question_arrived():
    prompt = answer._common(ASKED, WHO)

    assert "- 오늘: 2026-12-23(수)" in prompt
    assert "- 글이 온 날: 2026-12-22(화)" in prompt
    assert "- 이 요청의 아이: 새봄이" in prompt
    assert "- 이 아이의 반: 햇님반" in prompt
    assert "- 이 아이의 나이: 만 5세(흔히 7세 반이라고도 불러요)" in prompt


def test_missing_classroom_values_are_unknown_but_missing_keys_are_omitted():
    unknown = answer._common(ASKED, {"role": "학부모", "child": "새봄이", "classroom": None, "age_group": None})
    staff = answer._common(ASKED, {"role": "교직원"})

    assert "- 이 아이의 반: 모름" in unknown and "- 이 아이의 나이: 모름" in unknown
    assert "\n- 이 요청의 아이:" not in staff and "\n- 이 아이의 반:" not in staff
    assert "\n- 이 아이의 나이:" not in staff


def test_gather_writer_and_checker_share_card_and_only_writer_checker_get_situation_rules():
    gathered = Model({"calls": [], "done": True})
    gather("안내가 있나요?", Box(), gathered, today=ASKED, who=WHO)
    writer = Model({"text": "확인했어요.", "evidence": [{"chunk_id": 9, "quote": "햇님반 안내예요."}],
                    "no_evidence": False, "conflict": False})
    checker = Model({"passed": True, "issues": []})
    answer.write_answer("안내가 있나요?", [CHUNK], writer, checker, today=ASKED, who=WHO)

    assert SITUATION.exists()
    rules = answer._prompt("situation.md", "# 상황 카드 규칙", "## 알림장").strip()
    context = ["- 오늘: 2026-12-23(수)", "- 글이 온 날: 2026-12-22(화)", "- 이 요청의 아이: 새봄이",
               "- 이 아이의 반: 햇님반", "- 이 아이의 나이: 만 5세(흔히 7세 반이라고도 불러요)"]
    gather_system = gathered.calls[0][0]
    gather_payload = gathered.calls[0][1]
    writer_system, writer_payload = writer.calls[0]
    checker_system, checker_payload = checker.calls[0]
    assert all(line in gather_system and line in writer_system and line in checker_system for line in context)
    assert rules in writer_system and rules in checker_system and rules not in gather_system
    note_rules = answer._prompt("situation.md", "## 알림장").strip()
    assert note_rules not in writer_system and note_rules not in checker_system
    assert gather_payload["asked_on"] == answer.day_label(ASKED) and "today" not in gather_payload
    assert writer_payload["asked_on"] == checker_payload["asked_on"] == answer.day_label(ASKED)
    assert "today" not in writer_payload and "today" not in checker_payload


def test_classroom_name_is_protected_while_other_child_name_is_masked():
    who = {"role": "학부모", "child": "햇님반", "classroom": "햇님반", "age_group": 5}
    model = Model({"value": "햇님반"})
    wrapped = NameModel(model, ["햇님반", "바다"], protected=protected_names(who))
    from app.modules.requests.supervisor import SupervisorModel

    assert SupervisorModel(model, ["바다"], target={"child_name": "새봄이"},
                           classroom="햇님반").model.about.protected == ("새봄이", "햇님반")

    wrapped.json(answer._common(ASKED, who), json.dumps({"text": "햇님반 자료", "other": "바다"}, ensure_ascii=False))

    sent = model.calls[0][0] + json.dumps(model.calls[0][1], ensure_ascii=False)
    assert "햇님반" in sent and "바다" not in sent


def test_other_child_named_like_the_classroom_is_still_masked():
    """반 이름이 '바다'이고 다른 아이도 '바다'면, 반 이름을 지키려다 그 아이 이름이 나가면 안 돼요."""
    from agents.ask import About, Door

    who = {"role": "학부모", "child": "새봄이", "classroom": "바다", "age_group": 5}
    model = Model({"text": "확인했어요."})
    Door("답 쓰기", About(["바다"], protected_names(who)), model=model).json(
        answer._common(ASKED, who), json.dumps({"question": "바다가 새봄이를 밀었어요"}, ensure_ascii=False))
    sent = model.calls[0][0] + json.dumps(model.calls[0][1], ensure_ascii=False)
    assert "바다" not in sent and "새봄이" in sent


def test_staff_question_keeps_date_and_supply_rules_without_the_child_rule():
    """교직원이 '햇님반 소풍 준비물'을 물으면 이 아이의 반과 맞춰 볼 수 없어요. 1번 규칙만 빼요."""
    parent, staff = answer._situation_rules(WHO), answer._situation_rules({"role": "교직원"})
    assert "1. 질문이 당연하게" in parent and "1. 질문이 당연하게" not in staff
    assert all(rule in parent and rule in staff for rule in ("2. 자료 본문의 마감일", "3. 행사 준비물"))
    chunk = {**CHUNK, "content": "햇님반 안내예요."}
    writer = Model({"text": "안내예요.", "evidence": [{"chunk_id": 9, "quote": "햇님반 안내예요."}],
                    "no_evidence": False, "conflict": False})
    checker = Model({"passed": True, "issues": []})
    answer.write_answer("햇님반 안내가 뭐예요?", [chunk], writer, checker, who={"role": "교직원"})
    assert all(staff in model.calls[0][0] and "1. 질문이 당연하게" not in model.calls[0][0]
               for model in (writer, checker))


def test_extra_reply_uses_day_the_request_arrived(monkeypatch):
    from agents.graphs import answer as answer_graph
    from app.modules.documents import answer as documents, reply_service
    from app.modules.orchestration import entry

    asked = datetime.now(KST) - timedelta(days=1)
    req = {"id": uuid4(), "org_id": uuid4(), "created_at": asked, "urgency": "normal",
           "body": "내일 일정이 있나요?", "child_id": uuid4(), "classroom_id": uuid4()}
    who = {"role": "학부모", "child": "새봄이", "classroom": "햇님반", "age_group": 5,
           "today": datetime.now(KST).date()}
    seen = {}
    monkeypatch.setattr(entry, "transaction", lambda: nullcontext(None))
    monkeypatch.setattr(reply_service, "request_input", lambda *_: dict(req))
    monkeypatch.setattr(reply_service, "current_input", lambda *_: True)
    monkeypatch.setattr(reply_service, "_candidates", lambda *_: [])
    monkeypatch.setattr(documents, "request_who", lambda _: who)
    monkeypatch.setattr(entry.supervisor, "about", lambda _: NO_PERSON)

    def write(question, candidates, writer, checker, **kwargs):
        seen.update(kwargs)
        return {"text": "자료를 확인하고 있어요.", "no_evidence": False, "conflict": False}

    monkeypatch.setattr(answer_graph, "write_answer", write)
    event = SimpleNamespace(source_id=req["id"], input_version=1, org_id=req["org_id"], request_type="consultation",
                            scope=SimpleNamespace(child_id=req["child_id"]))
    item = SimpleNamespace(work_type="inquiry", evidence_span=(0, len(req["body"])))

    entry._extra_reply(event, item, [])

    assert seen["today"] == asked.date() and seen["who"] == who


def test_classification_cards_use_two_dates_and_hide_care_classroom(monkeypatch):
    from app.modules.requests import supervisor

    for kind in ("inquiry", "complaint", "consultation", "medication", "pickup"):
        model = Model({})
        who = WHO if kind not in ("medication", "pickup") else {key: WHO[key] for key in ("role", "child", "today")}
        supervisor.classify_request(kind, "내일 안내해 주세요", model, ASKED, who)
        system = model.calls[0][0]
        assert "{today}" not in system
        assert "- 오늘: 2026-12-23(수)" in system
        assert "- 글이 온 날: 2026-12-22(화)" in system
        if kind in ("medication", "pickup"):
            assert "- 이 요청의 아이: 새봄이" in system
            assert "- 이 아이의 반:" not in system and "- 이 아이의 나이:" not in system


def test_run_execute_passes_real_card_to_classifier(monkeypatch):
    from contextlib import nullcontext
    from app.modules.orchestration import entry
    from app.modules.requests import supervisor
    from app.modules.documents import answer as documents

    captured = {}
    current_parent = {"id": 7, "sender_role": "parent", "created_at": datetime(2026, 12, 22, tzinfo=KST)}
    newer_parent = {"id": 8, "sender_role": "parent", "created_at": datetime(2026, 12, 23, tzinfo=KST)}
    request = {"type": "inquiry", "child_id": "child", "classroom_id": "room", "child_name": "새봄이"}
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setattr(entry, "transaction", lambda: nullcontext(object()))
    monkeypatch.setattr(entry.commands, "get_request", lambda *_: request)
    monkeypatch.setattr(entry.commands, "messages", lambda *_: [current_parent, newer_parent])
    monkeypatch.setattr(documents, "request_who", lambda _: WHO)
    monkeypatch.setattr(entry, "dispatch", lambda *args, **kwargs: captured.update(dispatched=True))
    monkeypatch.setattr(supervisor, "classify_request", lambda *args: captured.update(args=args) or {
        "urgency": "normal", "items": []})
    monkeypatch.setattr(supervisor, "classify_items", lambda *args: ({}, []))
    from app.modules.requests import requests as request_module
    monkeypatch.setattr(request_module, "mixed_items", lambda *args: ({"urgency": "normal"}, []))
    monkeypatch.setattr(entry.audit, "plan", lambda *args: {})
    run = entry._Run(SimpleNamespace(request_type="inquiry", source_kind="request", source_id="rid", input_version=7,
                                     org_id="org", scope=SimpleNamespace(today=TODAY)), object(), "질문", {})
    run.prepare_notices = lambda *_: None
    run.execute({"seq": None})

    args = captured["args"]
    assert args[3] == ASKED and args[4]["child"] == "새봄이"
    assert "classroom" in args[4] and "age_group" in args[4]


def test_classify_scoped_without_model_skips_request_who(monkeypatch):
    from app.modules.requests import supervisor
    from app.modules.documents import answer as documents
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    monkeypatch.setattr(documents, "request_who", lambda *_: (_ for _ in ()).throw(AssertionError("must not load")))
    calls = []

    result = supervisor.classify_scoped({"type": "inquiry"}, "질문", lambda *args: calls.append(args) or {})

    assert result == {} and calls == [("inquiry", "질문")]


def test_classify_scoped_without_created_at_passes_none_asked(monkeypatch):
    from app.modules.requests import supervisor
    from app.modules.documents import answer as documents
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "test")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_: Model({}))
    monkeypatch.setattr(supervisor, "request_names", lambda *_: [])
    monkeypatch.setattr(documents, "request_who", lambda *_: {"role": "학부모", "child": None, "today": TODAY})
    calls = []

    supervisor.classify_scoped({"type": "inquiry"}, "질문", lambda *args: calls.append(args) or {})

    assert calls[0][3] is None and calls[0][4]["today"] == TODAY


def test_daily_note_and_consultation_prompts_replace_today_without_identity(monkeypatch):
    from agents.graphs import daily_note
    from agents import consultations

    common = daily_note.note_common("2026-12-22")
    assert "{today}" not in common and "- 알림장 날짜: 2026-12-22(화)" in common
    assert "- 이 아이의 반: 모름" in common and "- 이 아이의 나이: 모름" in common
    captured = {}

    class SummaryModel:
        def json(self, system, user):
            captured["system"] = system
            return {}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_: SummaryModel())
    consultations.summarize("교사: 확인", stub=False, day=ASKED)
    assert "{today}" not in captured["system"]


def test_staff_question_has_no_child_classroom_or_age_lines(monkeypatch):
    from app.core import staff_ask

    seen = {}

    def draft_answer(*args, **kwargs):
        seen.update(kwargs)
        prompt = answer._common(None, kwargs["who"])
        assert "- 이 요청의 아이:" not in prompt
        assert "- 이 아이의 반:" not in prompt and "- 이 아이의 나이:" not in prompt
        return {"text": "확인했어요.", "evidence": [], "conflict": False,
                "no_evidence": True, "check_result": {"passed": True}}

    monkeypatch.setattr(staff_ask.graph, "draft_answer", draft_answer)
    staff_ask.respond("질문", lambda *_: [], {})
    assert seen["who"] == {"role": "교직원"}


def test_request_who_always_keeps_child_key_without_child_id():
    from app.modules.documents.answer import request_who

    assert request_who({"child_name": "새봄이", "child_id": None})["child"] == "새봄이"
    assert request_who({"child_id": None})["child"] is None


@pytest.mark.parametrize("scope", [{"quote": "새나가면안됨", "child": "해당 안 함"}, "새나가면안됨", ["새나가면안됨"], 7, None])
@pytest.mark.parametrize("no_evidence", [False, True])
@pytest.mark.parametrize("passed", [False, True])
def test_scope_goes_only_to_the_checker(scope, no_evidence, passed):
    """대상 칸은 검사 AI만 봐요. 담임 카드에 실리는 초안·검사 결과·메모에는 없고, 모양이 틀려도 답은 나와요."""
    reply = {"scope": scope, "text": "확인했어요.", "evidence": [{"chunk_id": 9, "quote": "햇님반 안내예요."}],
             "no_evidence": no_evidence, "conflict": False, "teacher_note": "안내문을 봤어요."}
    verdict = {"passed": passed, "issues": [] if passed else [{"field": "대상", "problem": "다시 봐 주세요."}]}
    for who in (WHO, {"role": "교직원"}):
        writer, checker = Model(reply), Model(verdict)
        result = answer.write_answer("안내가 있나요?", [CHUNK], writer, checker, today=ASKED, who=who, reply_card=True)
        sent, payload = checker.calls[0]
        shown = json.dumps(result, ensure_ascii=False, default=str) + answer.card_text(result)
        assert "새나가면안됨" not in shown and "scope" not in shown and result["text"] and result["check_result"]
        parent = "classroom" in who
        assert (answer.SCOPE_WRITE in writer.calls[0][0]) is (answer.SCOPE_WRITE_RULE in writer.calls[0][0]) is parent
        assert (answer.SCOPE_CHECK_RULE in sent) is ("scope" in payload) is (parent and bool(scope))


# 12/30 QA: 활동 주제 줄에 행사와 준비물이 함께 적혀 있는데 '행사 준비물이라고 적히지 않았다'며 버렸어요.
THEME = {"chunk_id": 21, "document_title": "1월 월간 일정 — 개학·겨울 놀이·생일잔치", "location": "1월 우리 반 활동 주제",
         "effective_from": "2027-01-04",
         "content": "- 1/11~1/15는 겨울 놀이입니다. 얼음 관찰과 겨울 놀이 한마당을 합니다. 준비물은 물통·원 가방입니다."}
NOTICE = {"chunk_id": 22, "document_title": "1월 가정통신문 — 개학·행사·연말정산 서류", "location": "1월 겨울 놀이·생일잔치",
          "effective_from": "2026-12-28", "content": "- 1/15(금) 겨울 놀이 한마당을 합니다."}


def test_event_week_supplies_are_searched_and_the_rule_lets_writer_and_checker_use_them():
    from app.modules.documents.search import rank

    question = "1월 겨울 놀이 한마당 준비물은 뭐야? 참고한 통신문도 보여줘."
    rows = [{**chunk, "vector_score": None, "effective_from": date.fromisoformat(chunk["effective_from"])}
            for chunk in (NOTICE, THEME)]
    found = rank(rows, "겨울 놀이 한마당 준비물", date(2026, 12, 30), 8)
    assert found[0]["chunk_id"] == THEME["chunk_id"]

    text = "1월 15일 겨울 놀이 한마당이 있는 주의 준비물은 물통·원 가방이에요."
    writer = Model({"text": text, "evidence": [{"chunk_id": 21, "quote": "준비물은 물통·원 가방입니다"}],
                    "no_evidence": False, "conflict": False})
    checker = Model({"passed": True, "issues": []})
    result = answer.write_answer(question, found, writer, checker, today=date(2026, 12, 30), who={"role": "교직원"})

    assert result["text"] == text and [e["chunk_id"] for e in result["evidence"]] == [21]
    for system, payload in (writer.calls[0], checker.calls[0]):
        assert "행사 이름과 준비물이 같은 항목에 함께 적혀 있으면" in system
        assert "다른 항목에만 있는 준비물은 섞지 않는다" in system
