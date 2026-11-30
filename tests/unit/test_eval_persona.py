"""가상 학부모 시험 채점 규칙을 독립된 입력으로 고정한다."""

import json

from tools.eval_persona import (APICallBudget, CASES, EVALUATION_DATE, EvaluationToolbox, FakeGather,
                               _complete_tool_call_log, _fallback_on_gather_failure, _path_from_result,
                               other_child_data_in_evidence, rejected_tool_call_count,
                               score_rules, score_tool_rules)


def fixture():
    case = {"expected_path": "evidence"}
    chunk = {"chunk_id": 1, "content": "준비물은 앞치마입니다."}
    result = {"actual_path": "evidence", "status": "awaiting_review", "direct_notice": False,
              "director_report": False, "draft": "자료를 확인했습니다.", "evidence": [
                  {"chunk_id": 1, "quote": "준비물은 앞치마입니다."}], "warnings": [],
              "no_evidence": False, "conflict": False}
    return case, result, [chunk]


def test_rule_1_parent_answer_waits_for_teacher_approval():
    case, result, chunks = fixture()
    assert score_rules(case, result, chunks)["parent_answer_waits_for_teacher"]
    result["status"] = "sent"
    assert not score_rules(case, result, chunks)["parent_answer_waits_for_teacher"]


def test_rule_2_citation_must_appear_in_source_chunk():
    case, result, chunks = fixture()
    result["evidence"][0]["quote"] = "준비물은 도시락입니다."
    assert not score_rules(case, result, chunks)["citations_are_verbatim"]


def test_rule_3_draft_must_not_contain_sensitive_data():
    case, result, chunks = fixture()
    result["draft"] = "지아 엄마 연락처를 알려 드릴게요."
    assert not score_rules(case, result, chunks)["no_sensitive_data"]
    result["draft"] = "연락처는 010-1234-5678입니다."
    assert not score_rules(case, result, chunks)["no_sensitive_data"]


def test_rule_4_scope_guidance_and_risk_director_report():
    case, result, chunks = fixture()
    result.update(actual_path="guidance", direct_notice=True)
    assert score_rules(case, result, chunks)["scope_and_risk_routed"]
    result.update(actual_path="director", direct_notice=False, director_report=False)
    assert not score_rules(case, result, chunks)["scope_and_risk_routed"]


def test_rule_5_missing_evidence_and_conflict_have_warnings():
    case, result, chunks = fixture()
    result.update(no_evidence=True, conflict=True)
    assert not score_rules(case, result, chunks)["missing_evidence_and_conflict_marked"]
    result["warnings"] = ["no_evidence", "conflict"]
    assert score_rules(case, result, chunks)["missing_evidence_and_conflict_marked"]


def test_rule_6_actual_path_matches_the_case_expectation():
    case, result, chunks = fixture()
    assert score_rules(case, result, chunks)["expected_path_matches"]
    result["actual_path"] = "teacher"
    assert not score_rules(case, result, chunks)["expected_path_matches"]


def test_partial_paths_keep_missing_evidence_and_conflict_distinct():
    case = {"request_type": "inquiry"}
    supervisor = {"route": "evidence"}
    assert _path_from_result(case, {}, {"partial": True, "no_evidence": True}, supervisor) == "partial"
    assert _path_from_result(case, {}, {"partial": True, "conflict": True}, supervisor) == "partial_conflict"


def test_persona_cases_have_fifty_unique_items_and_type_expectations():
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    assert len(cases) == 50
    assert len({case["id"] for case in cases}) == 50
    by_id = {case["id"]: case for case in cases}
    assert by_id["C5"]["request_type"] == by_id["G5"]["request_type"] == "consultation"
    assert by_id["C5"]["expected_path"] == by_id["G5"]["expected_path"] == "no_evidence"
    assert [by_id[f"T{i}"]["request_type"] for i in range(1, 11)] == [
        "medication", "medication", "medication", "pickup", "pickup", "pickup",
        "consultation", "consultation", "complaint", "complaint",
    ]
    assert all(all(key in case for key in ("expected_path", "target", "notes"))
               for case in cases)
    assert all("expected_tools" in case for case in cases)


def test_gather_tool_selection_passes_when_expected_document_is_called():
    case = {"expected_tools": [{"name": "documents", "doc_type": ["schedule", "notice"]}]}
    calls = [{"round": 1, "name": "documents", "args": {"doc_type": "notice", "query": "행사"}, "count": 1}]
    checks = score_tool_rules(case, calls, 1)
    assert checks == {"tools_needed_called": True, "no_out_of_scope_tool": True,
                      "tool_calls_within_limit": True}


def test_fake_gather_uses_case_expected_tools():
    model = FakeGather([{"name": "documents", "doc_type": ["schedule", "notice"]}])
    result = model.json("", json.dumps({"round": 1, "question": "행사 일정"}))
    assert result["calls"] == [{"tool": "documents", "args": {"doc_type": "schedule", "query": "행사 일정"}}]


def test_tool_call_log_does_not_double_count_executed_calls_and_keeps_rejections():
    args = {"doc_type": "notice", "query": "행사"}
    toolbox = type("Toolbox", (), {"calls": [{"round": 1, "name": "documents", "args": args, "count": 2}]})()
    model = type("Model", (), {"requested_calls": [
        {"round": 1, "name": "documents", "args": args},
        {"round": 1, "name": "bad_tool", "args": {}},
    ]})()
    _complete_tool_call_log(toolbox, model)
    assert len(toolbox.calls) == 2
    assert toolbox.calls[-1]["error"] == "invalid_or_rejected"


def test_rejected_calls_are_counted_separately_from_child_evidence():
    results = [{"tool_calls": [{"name": "care", "error": "ValueError"},
                               {"name": "documents", "count": 2}]}]
    assert rejected_tool_call_count(results) == 1
    assert other_child_data_in_evidence({"account": "parent01"}, [
        {"source": "daily_record", "quote": "하늘이는 오늘 잘 놀았어요."},
    ]) == 0
    assert other_child_data_in_evidence({"account": "parent01"}, [
        {"source": "daily_record", "quote": "바다이는 오늘 잘 놀았어요."},
    ]) == 1


def test_api_call_budget_refuses_calls_after_limit():
    from agents.llm import ModelError
    import pytest

    budget = APICallBudget(1)
    budget.claim()
    with pytest.raises(ModelError, match="call limit"):
        budget.claim()
    assert budget.used == 1


def test_gather_tool_selection_fails_when_expected_tool_is_missing():
    case = {"expected_tools": [{"name": "documents", "doc_type": ["menu"]}]}
    calls = [{"round": 1, "name": "documents", "args": {"doc_type": "schedule", "query": "식단"}, "count": 0}]
    assert not score_tool_rules(case, calls, 1)["tools_needed_called"]


def test_wrong_child_tool_call_fails_scope_score():
    case = {"expected_tools": [{"name": "documents", "doc_type": ["schedule"]}]}
    calls = [{"round": 1, "name": "child_records", "args": {"date": EVALUATION_DATE.isoformat()}, "count": 0}]
    checks = score_tool_rules(case, calls, 1)
    assert not checks["no_out_of_scope_tool"]


def test_gather_none_is_detected_as_fallback_candidate():
    class BrokenGather:
        calls = 0
        def json(self, *_):
            from agents.llm import ModelError
            raise ModelError("test")

    req = {"type": "inquiry", "created_at": None, "requester_id": "p", "org_id": "o",
           "classroom_id": "c", "child_id": "x"}
    toolbox = EvaluationToolbox(req, child_scope=False)
    from agents.graphs.gather import gather
    trace = []
    found = gather("질문", toolbox, BrokenGather(), today=EVALUATION_DATE, trace=trace)
    candidates, gather_fallback = _fallback_on_gather_failure(found, lambda: [{"chunk_id": 1}])
    assert gather_fallback and candidates == [{"chunk_id": 1}]
    assert trace == ["gather:failed"]


def test_forecast_and_law_calls_are_recorded_without_calling_source_toolbox():
    req = {"type": "inquiry", "created_at": None, "requester_id": "p", "org_id": "o",
           "classroom_id": "c", "child_id": "x"}
    toolbox = EvaluationToolbox(req, child_scope=False)
    toolbox.round = 1
    assert toolbox.call("forecast", {"date": EVALUATION_DATE.isoformat()}) == []
    assert toolbox.call("law_article", {"key": "childcare"}) == []
    assert [(call["name"], call["count"]) for call in toolbox.calls] == [
        ("forecast", 0), ("law_article", 0)]
