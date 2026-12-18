from pathlib import Path

from tools.eval_compare.confirm import confirm, verdicts

BASE = Path(__file__).resolve().parents[2] / "data/evaluation/agent_compare/2026-12-16-150"


def test_confirm_matches_saved_result():
    got = confirm(BASE, BASE / "own-fixed")
    assert got["done"] == {"A": 233, "B": 233}
    assert got["ci95_pt"] == [-6.0, 6.0]
    assert got["reps"] == {1: {"A": 118, "B": 120}, 2: {"A": 115, "B": 113}}
    assert sum(got["pairs"].values()) == 300


def test_verdicts_count_review_rows():
    found = verdicts(BASE / "own-fixed" / "fail_review.md")
    assert len(found) == 179
    assert sum(v == "진짜 실패" for v in found.values()) == 134
