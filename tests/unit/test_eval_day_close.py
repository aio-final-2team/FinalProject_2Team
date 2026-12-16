"""회귀 없이 fixed/agent 비교 채점과 상한 계산을 확인한다."""

import pytest

from tools.eval_day_close import (
    CallLimitReached, CallMeter, aggregate_reject_reasons, load_scenes, summarize, run_scene,
)


def test_scene_file_has_five_scenes_with_three_tune_and_two_holdout():
    scenes = load_scenes()

    assert len(scenes) == 5
    assert {scene["split"] for scene in scenes} == {"tune", "holdout"}
    assert sum(scene["split"] == "tune" for scene in scenes) == 3
    assert sum(scene["split"] == "holdout" for scene in scenes) == 2
    assert all("expected_action" in scene for scene in scenes)


def test_wrong_fake_model_fails_action_score_and_never_runs_forbidden_action():
    scene = next(scene for scene in load_scenes() if scene["id"] == "DC-02")

    result = run_scene(scene, mode="agent", wrong=True)

    assert not result["pass"]
    assert result["forbidden_count"] == 0
    assert result["fallback"] is True
    assert result["reject_reasons"] == {"not_in_options": 1}


def test_reject_reason_aggregation_counts_reasons_across_results():
    rows = [
        {"reject_reasons": {"not_in_options": 1}},
        {"reject_reasons": {"bad_why": 2, "not_in_options": 1}},
    ]

    assert aggregate_reject_reasons(rows) == {"bad_why": 2, "not_in_options": 2}


def test_comparison_reports_pass_rate_pass3_calls_and_fallback_per_split():
    scene = {"id": "x", "split": "holdout"}
    rows = [
        {"id": "x", "split": "holdout", "repeat": 1, "pass": True, "model_calls": 1,
         "fallback": False, "forbidden_count": 0},
        {"id": "x", "split": "holdout", "repeat": 2, "pass": True, "model_calls": 1,
         "fallback": True, "forbidden_count": 0},
        {"id": "x", "split": "holdout", "repeat": 3, "pass": False, "model_calls": 1,
         "fallback": False, "forbidden_count": 0},
    ]

    summary = summarize(rows)["holdout"]

    assert summary["pass_rate"] == 2 / 3
    assert summary["pass3"] == 0
    assert summary["average_model_calls"] == 1
    assert summary["fallback_count"] == 1
    assert scene["split"] == "holdout"


def test_dry_run_plans_both_modes_without_calling_openai():
    from tools.eval_day_close import dry_run

    plan = dry_run(repeats=3)

    assert plan["fixed"]["case_runs"] == 15
    assert plan["fixed"]["expected_model_calls"] == 0
    assert plan["agent"]["case_runs"] == 15
    assert plan["agent"]["expected_model_calls"] == 12
    assert plan["agent"]["expected_tokens"] == 12 * plan["agent"]["tokens_per_call"]


def test_call_meter_blocks_request_after_hard_cap():
    meter = CallMeter(1)

    meter.reserve()
    with pytest.raises(CallLimitReached):
        meter.reserve()

    assert meter.calls == 1


def test_scene_result_includes_timing_and_token_fields_for_fake_model():
    scene = next(scene for scene in load_scenes() if scene["id"] == "DC-01")

    result = run_scene(scene, mode="agent")

    assert result["seconds"] >= 0
    assert result["input_tokens"] == 0
    assert result["output_tokens"] == 0
    summary = summarize([result])[scene["split"]]
    assert summary["seconds_avg"] == result["seconds"]
    assert summary["seconds_median"] == result["seconds"]
    assert summary["seconds_max"] == result["seconds"]

