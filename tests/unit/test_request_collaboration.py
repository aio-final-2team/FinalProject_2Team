"""협업 그래프의 인계·합치기·돌려보내기 시험."""

import json

import pytest

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from agents.graphs.request_collaboration import build_graph


def run_graph(route="inquiry", **steps):
    calls = []

    def prepare(request_id, selected, answer=None, classification=None):
        calls.append((request_id, selected))
        return "card-1"

    graph = build_graph(InMemorySaver(), lambda _: route, prepare, lambda _: "done", **steps)
    config = {"configurable": {"thread_id": "request-1"}}
    result = graph.invoke({"request_id": "request-1"}, config)
    return graph, config, result, calls


def test_supervisor_hands_consultation_to_memory_and_card():
    graph, config, result, calls = run_graph("consultation")
    assert result["__interrupt__"] and calls == [("request-1", "consultation")]
    assert graph.invoke(Command(resume=True), config)["outcome"] == "done"


def test_send_merges_search_and_memory_before_writing():
    seen = []

    def write(state):
        seen.append(state["parallel"])
        return {"passed": True}

    _, _, result, _ = run_graph(search=lambda _: [1], load_memory=lambda _: [2], write=write)
    assert result["__interrupt__"]
    assert seen == [{"chunks": [1], "search_failed": False, "memories": [2], "memory_failed": False}]


def test_checker_returns_once_then_passes():
    attempts = []

    def check(state):
        attempts.append(state["attempt"])
        return {"passed": bool(state["attempt"]), "issues": [] if state["attempt"] else ["고칠 문제"]}

    _, _, result, _ = run_graph(check=check)
    assert result["__interrupt__"] and attempts == [0, 1]


def test_checker_limit_hands_off_to_person():
    _, _, result, calls = run_graph(check=lambda _: {"passed": False, "issues": ["고칠 문제"]})
    assert result["handoff"] and result["attempt"] == 2
    assert result["__interrupt__"] and len(calls) == 1


GOOD_DRAFT = {"text": "[TEST] 앞치마와 팔토시를 챙겨 주세요.", "no_evidence": False, "conflict": False,
              "teacher_note": "[TEST] 담임 확인 메모",
              "evidence": [{"chunk_id": 1, "quote": "앞치마", "score": 0.9}]}


def captured_answer(**steps):
    captured = []
    graph = build_graph(InMemorySaver(), lambda _: "inquiry",
                        lambda _id, _route, answer, _fields: captured.append(answer) or "card-1",
                        lambda _: "done", search=lambda _: [1], **steps)
    state = graph.invoke({"request_id": "request-1"}, {"configurable": {"thread_id": "request-1"}})
    return state, captured[0]


def test_checker_limit_keeps_last_draft_with_failed_check():
    issue = {"field": "날짜", "problem": "[TEST] 날짜가 지났다는 말이 없어요."}
    state, answer = captured_answer(write=lambda _: {"draft": dict(GOOD_DRAFT)},
                                    check=lambda _: {"passed": False, "issues": [issue]})
    assert state["handoff_reason"] == "check_limit" and answer["handoff"]
    assert answer["text"] == GOOD_DRAFT["text"] and answer["evidence"] == GOOD_DRAFT["evidence"]
    assert answer["check_result"] == {"passed": False, "issues": [issue], "attempt": 3}
    assert answer["teacher_note"] == GOOD_DRAFT["teacher_note"]


def test_checker_failure_keeps_draft_and_says_it_was_not_checked():
    def broken(_):
        raise RuntimeError("[TEST] 검사 모델 오류")

    state, answer = captured_answer(write=lambda _: {"draft": dict(GOOD_DRAFT)}, check=broken)
    assert state["handoff_reason"] == "check_failed" and answer["text"] == GOOD_DRAFT["text"]
    assert answer["check_result"]["issues"] == [{"field": "출처", "problem": "검사하지 못했어요."}]
    assert answer["teacher_note"] == GOOD_DRAFT["teacher_note"]


def test_sensitive_issue_still_blanks_draft_at_check_limit():
    issue = {"field": "민감정보", "problem": "[TEST] 전화번호가 있어요."}
    _, answer = captured_answer(write=lambda _: {"draft": dict(GOOD_DRAFT)},
                                check=lambda _: {"passed": False, "issues": [issue]})
    assert answer["text"] == "" and answer["check_result"]["issues"] == [issue]
    assert answer["teacher_note"] == GOOD_DRAFT["teacher_note"]


MISQUOTED_DRAFT = {"text": "자료에서 확인되지 않아 선생님 확인이 필요해요.", "evidence": [], "no_evidence": True,
                   "conflict": False, "partial": False, "misquoted": True}


def test_misquote_is_rewritten_with_the_reason_then_passes():
    seen = []

    def write(state):
        seen.append(state["issues"])
        return {"draft": dict(GOOD_DRAFT) if state["attempt"] else dict(MISQUOTED_DRAFT)}

    state, answer = captured_answer(write=write, check=lambda _: {"passed": True, "issues": []})
    assert not state.get("handoff") and answer["text"] == GOOD_DRAFT["text"]
    assert answer["teacher_note"] == GOOD_DRAFT["teacher_note"]
    assert seen[0] == [] and "글자 그대로" in seen[1][0]["problem"]
    assert answer["check_result"] == {"passed": True, "issues": [], "attempt": 2}


def test_misquote_every_time_hands_off_with_the_real_reason():
    calls = []
    state, answer = captured_answer(write=lambda _: calls.append(1) or {"draft": dict(MISQUOTED_DRAFT)},
                                    check=lambda _: pytest.fail("인용이 안 맞는 글은 검사로 가지 않아요"))
    assert len(calls) == 3 and state["handoff_reason"] == "misquoted"
    assert answer["text"] == "" and answer["no_evidence"]
    assert answer["check_result"]["issues"] == [
        {"field": "출처", "problem": "인용문이 자료와 글자 그대로 맞지 않았어요."}]


def test_partial_fact_misquote_every_time_hands_off_without_draft():
    # 전체 evidence 인용은 맞아 no_evidence=False인데 부분 fact 인용이 틀린 글(영민 리뷰 12/03 재현)
    draft = {**GOOD_DRAFT, "text": "[TEST] 준비물은 앞치마와 현금 5만원이에요.", "misquoted": True}
    calls = []
    state, answer = captured_answer(write=lambda _: calls.append(1) or {"draft": dict(draft)},
                                    check=lambda _: pytest.fail("인용이 안 맞는 글은 검사로 가지 않아요"))
    assert len(calls) == 3 and state["handoff_reason"] == "misquoted"
    assert answer["text"] == "" and answer["no_evidence"] and answer["evidence"] == []
    assert answer["check_result"]["issues"] == [
        {"field": "출처", "problem": "인용문이 자료와 글자 그대로 맞지 않았어요."}]


@pytest.mark.parametrize("reply", ["ok", {"passed": "true", "issues": []},
                                          {"passed": True, "issues": ["문제"]}])
def test_malformed_checker_callback_hands_off_instead_of_passing(reply):
    _, _, result, _ = run_graph(check=lambda _: reply)
    assert result["handoff"] and result["handoff_reason"] == "check_failed"


def test_search_failure_hands_off_and_memory_failure_continues():
    def fail(_):
        raise RuntimeError("도구 실패")

    _, _, search_result, _ = run_graph(search=fail)
    assert search_result["handoff"] and search_result["__interrupt__"]
    _, _, memory_result, _ = run_graph(load_memory=fail)
    assert memory_result["parallel"]["memory_failed"] and not memory_result.get("handoff")


def test_same_fake_card_and_outcome_as_original_graph():
    from agents.graphs.request import build_graph as build_original

    for route in ("inquiry", "consultation", "complaint", "other"):
        for build in (build_original, build_graph):
            graph = build(InMemorySaver(), lambda _: route, lambda *_: "card-1", lambda _: "done")
            config = {"configurable": {"thread_id": f"{route}-{build.__module__}"}}
            result = graph.invoke({"request_id": "request-1"}, config)
            if route == "other":
                assert result["route"] == "other" and "__interrupt__" not in result
            else:
                assert result["card_id"] == "card-1" and result["__interrupt__"]
                assert graph.invoke(Command(resume=True), config)["outcome"] == "done"


def test_supervisor_skips_send_for_risky_inquiry_and_complaint():
    for route in ("inquiry", "complaint"):
        calls = []

        def forbidden(_):
            raise AssertionError("위험 요청에서는 자료·기억을 읽지 않아요")

        def prepare(request_id, selected, answer, classification):
            calls.append((selected, classification["risk_level"]))
            return "card-1"

        graph = build_graph(InMemorySaver(), lambda _: route, prepare, lambda _: "done",
                            search=forbidden, load_memory=forbidden, write=forbidden, check=forbidden,
                            high_risk=lambda _: {"risk_level": "urgent"})
        result = graph.invoke({"request_id": "request-1"},
                              {"configurable": {"thread_id": f"risk-{route}"}})
        assert result["__interrupt__"] and result["skip_draft"]
        assert calls == [(route, "urgent")]


@pytest.mark.parametrize("route", ["inquiry", "complaint"])
def test_uncertain_still_writes_and_checks_draft(route):
    # 판단 필요도 초안을 써 둬요. 승인은 재분류 전까지 카드 API가 막아요(긴급만 초안을 건너뛰어요).
    saved = []

    def prepare(request_id, selected, answer, classification):
        saved.append((answer["text"], classification["risk_level"]))
        return "card-1"

    graph = build_graph(InMemorySaver(), lambda _: route, prepare, lambda _: "done",
                        search=lambda _: [{"chunk_id": 1}], load_memory=lambda _: [],
                        write=lambda _: {"draft": {"text": "[TEST] 초안", "no_evidence": False}},
                        check=lambda _: {"passed": True},
                        high_risk=lambda _: {"risk_level": "uncertain", "risk_reason": "[TEST] 이유"})
    result = graph.invoke({"request_id": "request-1"}, {"configurable": {"thread_id": f"uncertain-{route}"}})
    assert result["__interrupt__"] and not result["skip_draft"]
    assert saved == [("[TEST] 초안", "uncertain")]


def test_memory_failure_keeps_draft_and_marks_warning():
    answers = []

    def broken(_):
        raise RuntimeError("기억 읽기 실패")

    def prepare(request_id, selected, answer, classification):
        answers.append(answer)
        return "card-1"

    graph = build_graph(InMemorySaver(), lambda _: "inquiry", prepare, lambda _: "done",
                        search=lambda _: [{"chunk_id": 1}], load_memory=broken,
                        write=lambda _: {"draft": {"text": "확인된 답", "evidence": [],
                                                    "no_evidence": False, "conflict": False}},
                        check=lambda _: {"passed": True, "issues": []})
    graph.invoke({"request_id": "request-1"}, {"configurable": {"thread_id": "memory-warning"}})
    assert answers[0]["text"] == "확인된 답"
    assert answers[0]["check_result"]["memory_unavailable"] is True


def test_partial_answer_reaches_teacher_card_with_evidence_and_warning():
    from agents.graphs.answer import draft_answer

    question = "재롱잔치 날짜랑 준비물이랑 그날 하원 시간 바뀌는지 알려주세요"
    chunks = [{"chunk_id": 21, "content": "재롱잔치는 12월 12일이고 준비물은 흰 양말입니다.", "score": 0.9}]

    class Writer:
        def json(self, *_):
            return {"text": "재롱잔치는 12월 12일이고 준비물은 흰 양말이에요.",
                    "evidence": [{"chunk_id": 21, "quote": chunks[0]["content"]}],
                    "facts": [{"text": "재롱잔치는 12월 12일이고 준비물은 흰 양말이에요.",
                               "evidence": [{"chunk_id": 21, "quote": chunks[0]["content"]}]}],
                    "no_evidence": True, "conflict": False, "partial": True,
                    "unanswered": ["하원 시간 변경은 선생님이 확인한 뒤 알려 드릴게요."]}

    class Checker:
        def json(self, *_):
            return {"passed": True, "issues": []}

    draft = draft_answer(question, lambda *_: chunks, Writer(), Checker())
    cards = []
    graph = build_graph(
        InMemorySaver(), lambda _: "inquiry",
        lambda _id, route, answer, _fields: cards.append((route, answer)) or "card-1",
        lambda _: "done", search=lambda _: chunks, load_memory=lambda _: [],
        write=lambda _: {"draft": draft},
        check=lambda state: {"passed": state["draft"]["check_result"]["passed"], "issues": []},
    )

    result = graph.invoke({"request_id": "request-1"}, {"configurable": {"thread_id": "partial"}})

    assert result["__interrupt__"] and not result.get("handoff")
    route, answer = cards[0]
    assert route == "inquiry"
    assert answer["partial"] and answer["no_evidence"]
    assert answer["evidence"] == draft["evidence"]
    assert "재롱잔치는 12월 12일" in answer["text"]
    assert "선생님이 확인한 뒤 알려 드릴게요." in answer["text"]
    assert answer["check_result"]["passed"]


@pytest.mark.parametrize("question, reply, expected_count", [
    ("겨울방학은 언제부터 언제까지예요?", {"text": "날짜가 달라요", "no_evidence": False,
      "conflict": True, "evidence": [{"chunk_id": 1, "quote": "12월 24일"},
                                      {"chunk_id": 2, "quote": "12월 26일"}]}, 2),
    ("소풍 준비물이 뭐예요?", {"text": "확인 필요", "no_evidence": True,
      "conflict": False, "evidence": [{"chunk_id": 1, "quote": "12월 24일"},
                                       {"chunk_id": 2, "quote": "12월 26일"}]}, 2),
    ("김장 준비물이 뭐예요?", {"text": "앞치마와 팔토시", "no_evidence": False,
      "conflict": False, "evidence": [{"chunk_id": 1, "quote": "12월 24일"}]}, 1),
])
def test_handoff_matches_original_answer_with_fake_model(question, reply, expected_count):
    from agents.graphs.answer import _verify, draft_answer

    chunks = [{"chunk_id": 1, "content": "12월 24일 앞치마와 팔토시", "score": 0.9},
              {"chunk_id": 2, "content": "12월 26일", "score": 0.8}]

    class FakeModel:
        def json(self, *_):
            return reply

    class FakeChecker:
        def json(self, *_):
            return {"passed": True, "issues": []}

    original = draft_answer(question, lambda kind, _: chunks if kind == "notice" else [],
                            FakeModel(), FakeChecker())
    captured = []
    graph = build_graph(InMemorySaver(), lambda _: "inquiry",
                        lambda _id, _route, answer, _fields: captured.append(answer) or "card-1",
                        lambda _: "done", search=lambda _: chunks,
                        write=lambda _: {"draft": _verify(reply, chunks, [])},
                        check=lambda _: {"passed": True, "issues": []})
    config = {"configurable": {"thread_id": question}}
    state = graph.invoke({"request_id": "request-1"}, config)
    answer = captured[0]
    assert state["__interrupt__"]
    assert len(answer["evidence"]) == expected_count
    assert answer["evidence"] == original["evidence"]
    assert answer["no_evidence"] == original["no_evidence"]
    assert answer["conflict"] == original["conflict"]
    assert answer["check_result"] == original["check_result"]
    # 근거 없음·충돌 인계는 글을 비운다(검사만 못 넘은 초안과 다르다).
    assert answer["text"] == ("" if answer.get("handoff") else original["text"])
    assert "evidence" not in graph.get_state(config).values


NO_EVIDENCE_DRAFT = {"text": "자료에서 확인되지 않아 선생님 확인이 필요해요.", "evidence": [], "no_evidence": True,
                     "conflict": False, "partial": False,
                     "teacher_note": "[TEST] '12월 행사 안내'를 찾아봤는데 소풍 준비물은 없었어요."}


def test_no_evidence_handoff_carries_ai_reason_and_checked_honest_reply():
    honest = "[TEST] 자료에서 확인하지 못했어요. 선생님이 확인한 뒤 알려 드릴게요."
    state, answer = captured_answer(write=lambda _: {"draft": {**NO_EVIDENCE_DRAFT, "honest_text": honest}},
                                    check=lambda _: pytest.fail("근거 없는 글은 작성 단계에서 이미 검사를 거쳐요"))
    assert state["handoff_reason"] == "no_evidence" and answer["text"] == honest
    assert answer["check_result"]["issues"] == [{"field": "출처", "problem": "자료에서 근거를 찾지 못했어요."}]
    assert answer["teacher_note"] == NO_EVIDENCE_DRAFT["teacher_note"]


def test_unverified_document_name_stays_only_in_teacher_note():
    title = "3월 원비 안내"
    note = f"[TEST] '{title}'를 찾아봤는데 소풍 준비물은 없었어요."
    def write(state):
        assert title not in json.dumps(state["parallel"]["chunks"], ensure_ascii=False)
        return {"draft": {**NO_EVIDENCE_DRAFT, "teacher_note": note}}

    _, answer = captured_answer(write=write)
    assert title not in json.dumps(answer["check_result"], ensure_ascii=False)
    assert answer["check_result"]["issues"] == [{"field": "출처", "problem": "자료에서 근거를 찾지 못했어요."}]
    assert answer["teacher_note"] == note


def broken(_):
    raise RuntimeError("[TEST] 오류")


@pytest.mark.parametrize("field,text_kept", [("날짜", True), ("민감정보", False)])
def test_failed_rewrite_hands_off_the_first_note_and_reasons(field, text_kept):
    from agents.graphs.answer import WRITE_FAILED
    drafts = iter([{"draft": {**GOOD_DRAFT, "teacher_note": "[TEST] 담임 메모"}}])
    found = {"field": field, "problem": "[TEST] 걸린 이유"}
    _, answer = captured_answer(write=lambda _: next(drafts), check=lambda _: {"passed": False, "issues": [found]})
    assert answer["handoff"] and answer["check_result"]["passed"] is False
    assert answer["teacher_note"] == "[TEST] 담임 메모" and bool(answer["text"]) is text_kept
    assert answer["check_result"]["issues"] == [found, {"field": "출처", "problem": WRITE_FAILED}]


def test_rejected_honest_reply_hands_off_with_the_checker_reason():
    found = {"field": "누락", "problem": "[TEST] 걸린 이유"}
    _, answer = captured_answer(write=lambda _: {"draft": {**NO_EVIDENCE_DRAFT, "honest_issues": [found]}})
    assert answer["text"] == "" and answer["check_result"]["issues"][1:] == [found]


@pytest.mark.parametrize("steps", [
    {"write": lambda _: {"draft": dict(NO_EVIDENCE_DRAFT)}},                                    # 근거 없음(AI 사정)
    {"write": lambda _: {"draft": {**NO_EVIDENCE_DRAFT, "teacher_note": ""}}},                  # 근거 없음(사정 없음)
    {"write": lambda _: {"draft": {**NO_EVIDENCE_DRAFT, "no_evidence": False, "conflict": True}}},  # 자료 충돌
    {"write": lambda _: {"draft": dict(MISQUOTED_DRAFT)}},                                      # 인용 불일치
    {"write": broken},                                                                           # 작성 실패
    {"search": broken, "write": lambda _: {"draft": dict(GOOD_DRAFT)}},                         # 검색 실패
    {"write": lambda _: {"draft": dict(GOOD_DRAFT)}, "check": broken},                          # 검사 실패
    {"write": lambda _: {"draft": dict(GOOD_DRAFT)},
     "check": lambda _: {"passed": False, "issues": [{"field": "날짜", "problem": "[TEST] 날짜"}]}},  # 검사 한도
])
def test_no_handoff_card_is_left_without_both_text_and_reason(steps):
    captured = []
    graph = build_graph(InMemorySaver(), lambda _: "inquiry",
                        lambda _id, _route, answer, _fields: captured.append(answer) or "card-1",
                        lambda _: "done", **{"search": lambda _: [1], **steps})
    graph.invoke({"request_id": "request-1"}, {"configurable": {"thread_id": "request-1"}})
    answer = captured[0]
    assert answer["handoff"] and answer["check_result"]["passed"] is False
    problems = [item["problem"] for item in answer["check_result"]["issues"]]
    assert problems and all(isinstance(problem, str) and problem.strip() for problem in problems)
