"""고정 초안 검사 실험이 입력을 고정하고 호출 상한을 지키는지 확인한다."""

import hashlib
import json

import pytest

from agents.llm import OpenAIModel
from tools.eval_checker_fixed import CappedChecker, CASES, MAX_CALLS, ROOT, experiment_plan


def test_plan_uses_all_six_runs_and_stays_within_cap():
    prompts, drafts, planned = experiment_plan()
    assert planned == 96 < MAX_CALLS
    assert set(prompts) == {"A", "B", "C"}
    assert len(set(prompts.values())) == 3
    assert all(len(drafts[case]) == 8 for case in CASES)
    assert all(len({row["source"] for row in drafts[case]}) == 6 for case in CASES)
    assert sum(bool(row["lines"]) for row in drafts["ND-15"]) == 4


@pytest.mark.parametrize(("version", "revision", "expected_sha"), [
    ("v0.3", "c33530da550c754c61b97c71b21c074d9984bc8b",
     "3b9421f756d9dc3de69135cb93095f7d2bd513dc08f792881d08717ff90a2365"),
    ("v0.4", "aba850d1b13c6ecee33ffa3beff6999066e667ff",
     "6b99790312f42d7bca29dbaaded51ebe439d678c7a6b3cdb795a48408b556005"),
])
def test_fixed_checker_versions_match_original_git_blobs(version, revision, expected_sha):
    path = ROOT / "data/evaluation/daily_note/checker_versions" / f"checker_{version}.md"
    raw = path.read_text(encoding="utf-8")
    assert raw.splitlines()[0] == f"<!-- original commit: {revision} -->"
    frozen = raw.partition("\n")[2]
    assert hashlib.sha256(frozen.encode()).hexdigest() == expected_sha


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
