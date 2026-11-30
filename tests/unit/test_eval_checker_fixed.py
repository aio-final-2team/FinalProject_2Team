"""고정 초안 검사 실험이 입력을 고정하고 호출 상한을 지키는지 확인한다."""

import json

import pytest

from agents.llm import OpenAIModel
from tools.eval_checker_fixed import CappedChecker, CASES, MAX_CALLS, experiment_plan


def test_plan_uses_all_six_runs_and_stays_within_cap():
    prompts, drafts, planned = experiment_plan()
    assert planned == 96 < MAX_CALLS
    assert set(prompts) == {"A", "B", "C"}
    assert len(set(prompts.values())) == 3
    assert all(len(drafts[case]) == 8 for case in CASES)
    assert all(len({row["source"] for row in drafts[case]}) == 6 for case in CASES)
    assert sum(bool(row["lines"]) for row in drafts["ND-15"]) == 4


def test_condition_a_removes_only_date(monkeypatch):
    seen = []
    monkeypatch.setattr(OpenAIModel, "json", lambda self, system, user: seen.append(json.loads(user)) or {})
    checker = CappedChecker()
    checker.without_date = True
    checker.json("system", json.dumps({"note_date": "2026-11-16(월)", "child_memo": "메모"}))
    assert seen == [{"child_memo": "메모"}]
    checker.without_date = False
    checker.json("system", json.dumps({"note_date": "2026-11-16(월)", "child_memo": "메모"}))
    assert seen[1]["note_date"] == "2026-11-16(월)"


def test_cap_stops_before_next_network_request():
    checker = CappedChecker()
    checker.calls = MAX_CALLS
    with pytest.raises(RuntimeError, match="상한"):
        checker._call("system", "user")


def test_positive_plan_uses_same_eight_slots_under_85_calls():
    cases = ("ND-06", "ND-07", "ND-09", "ND-12", "ND-20")
    _, drafts, planned = experiment_plan(cases, ("A", "C"))
    assert planned == 80
    assert all(len(drafts[case]) == 8 for case in cases)
    assert sum(not any(line["key"] == "child" for line in row["lines"])
               for row in drafts["ND-09"]) == 7
    assert sum(not any(line["key"] == "child" for line in row["lines"])
               for row in drafts["ND-20"]) == 8
