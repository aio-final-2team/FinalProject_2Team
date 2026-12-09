"""가짜 자료 찾기 모델의 과정 채점과 분리 요약 계약."""

import json

from tools.eval_daily_note import (
    GatherCallLedger,
    RoundTrackingModel,
    ScriptedGatherModel,
    default_repeat,
    estimate_comparison,
    load_gather_cases,
    score_tool_process,
    summarize_comparison,
)


def test_tool_case_set_has_six_cases_and_tune_holdout_split():
    cases = load_gather_cases()

    assert len(cases) == 6
    assert sum(case["split"] == "tune" for case in cases) == 4
    assert sum(case["split"] == "holdout" for case in cases) == 2
    assert all("expected_tools" in case and "forbidden" in case for case in cases)


def test_dry_run_excludes_skipped_empty_memos_when_gather_is_off():
    cases = [{"memo": "", "expected_tools": ["child_photos"]}, {"memo": "한 문장"}]

    off = estimate_comparison("off", cases, repeats=1)
    agent = estimate_comparison("agent", cases, repeats=1)

    assert off["expected_model_calls"] == 2
    assert agent["expected_model_calls"] == 6


def test_comparison_defaults_to_three_repeats_without_changing_legacy_default():
    assert default_repeat(None, compare=True) == 3
    assert default_repeat(None, compare=False) == 1


def test_process_score_detects_missing_required_tool_and_cross_child_scope():
    case = {"expected_tools": ["child_photos"], "forbidden": ["other_child_scope"]}

    score = score_tool_process(case, [{"round": 1, "name": "child_photos", "count": 1,
                                       "args": {"child_name": "다온"}}], rounds=1,
                             fallback=False)

    assert score == {"tools_needed_called": True, "no_out_of_scope_tool": False,
                     "tool_calls_within_limit": True}
    missing = score_tool_process(case, [], rounds=1, fallback=False)
    assert missing["tools_needed_called"] is False
    over_limit = score_tool_process(
        {"expected_tools": [], "forbidden": []},
        [{"round": 1, "name": "child_photos", "count": 4, "args": {}}],
        rounds=1, fallback=False)
    assert over_limit["tool_calls_within_limit"] is False


def test_deliberately_wrong_fake_gather_choice_fails_process_score():
    case = {"id": "GATHER-04", "note_date": "2026-12-07", "child_name": "가온",
            "expected_tools": ["child_photos"], "forbidden": ["other_child_scope"]}
    ledger = GatherCallLedger()
    fake = RoundTrackingModel(ScriptedGatherModel(case, wrong=True), ledger)
    answer = fake.json("", json.dumps({"round": 1}))
    for call in answer["calls"]:
        ledger.calls.append({"round": ledger.round, "name": call["tool"], "count": 1,
                             "args": call["args"]})

    result = score_tool_process(case, ledger.calls, rounds=ledger.round, fallback=False)

    assert result["tools_needed_called"] is True
    assert result["no_out_of_scope_tool"] is False


def test_comparison_summary_reports_pass3_and_tool_metrics_per_split():
    rows = [
        {"id": "c1", "split": "tune", "repeat": 1, "pass": True, "tool_calls": [],
         "gather_fallback": False, "cross_child_count": 0, "trace": []},
        {"id": "c1", "split": "tune", "repeat": 2, "pass": True, "tool_calls": [],
         "gather_fallback": False, "cross_child_count": 0,
         "trace": [{"step": "gather", "result": "failed", "reason": "bad_args_type"}]},
        {"id": "c1", "split": "tune", "repeat": 3, "pass": True, "tool_calls": [],
         "gather_fallback": True, "cross_child_count": 0,
         "trace": [{"step": "gather", "result": "failed", "reason": "bad_args_type"},
                   {"step": "gather", "result": "failed", "reason": "tool_error:RuntimeError"}]},
    ]

    result = summarize_comparison(rows)["tune"]

    assert result["pass_rate"] == 1
    assert result["pass3"] == 1
    assert result["average_tool_calls"] == 0
    assert result["fallback_count"] == 1
    assert result["gather_fail_reasons"] == {"bad_args_type": 2, "tool_error:RuntimeError": 1}

