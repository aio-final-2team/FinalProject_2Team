"""가상 실행 기록만으로 계약·문턱·가림과 실패 분모를 확인해요."""

from datetime import datetime, timedelta

import pytest

from agents.compare.designs import DESIGNS
from agents.compare.supervisor import _group
from agents.guardrails.sensitive import mask_nested
from tools.eval_compare import report, score

CASES = score.contracts()


def sample(key, draft=None):
    case = CASES[key]
    cards = []
    if draft is not None:
        target = case["expected_cards"][0]
        cards.append(dict(kind=target["kind"], event_id="main", version=1, classroom_id=target["classroom_id"],
                          child_id=target["child_id"], draft=draft, status="pending"))
    step = dict(event_id="main", body=case["event"][0]["body"], cards=cards, groups=_group(cards),
                holds=[{"reason": "보류"}] if case["expect_hold"] else [], tools=[], handoffs=[])
    row = dict(case_id=key, rep=1, design="A", mode="live", seconds=2, steps=[step],
               totals=dict(calls=1, failures=0, fallbacks=0, missing_usage=0, prompt_tokens=9,
                           completion_tokens=1, max_prompt_tokens=9, cached_tokens=3, handoffs=0))
    return case, row, step


def test_frozen_before_parsing(tmp_path):
    (tmp_path / "cases.json").write_text("broken")
    (tmp_path / "cases.json.sha256").write_text("x  cases.json")
    with pytest.raises(ValueError, match="SHA-256"):
        score.contracts(tmp_path)


def test_masked_reference_and_final_text_only():
    refs = [g[0] for g in CASES["C04"]["evidence_ids"]["main.director_report"]]
    assert refs != mask_nested(refs)
    for ids in (refs, mask_nested(refs)):
        draft = dict(text="15 시에 블록을 함께", evidence_ids=ids, check_result={"issues": ["기침약"]})
        case, row, step = sample("C04", draft)
        assert score.grade(case, row)["passed"]
        draft["evidence_ids"] = ids[:1]
        assert not score.grade(case, row)["passed"]
        draft.update(text="15시", evidence=[dict(record_id=ids[1], quote="블록을 함께")])
        assert not score.grade(case, row)["passed"]


def test_stage_hold_escalation_and_error_denominator():
    case, row, step = sample("Q06")
    assert not score.grade(case, row)["passed"]
    step["escalations"] = [{"reason": "human"}]
    good = score.grade(case, row)
    assert good["passed"]
    row.update(steps=[{"error": "case"}], seconds=None)
    stats = score.summarize([good, score.grade(case, row)])
    assert (stats["rate"], stats["untimed"], stats["tokens"]) == (50, 1, 10)


def test_only_success_without_usage_defers_token_vote():
    case, row, step = sample("Q01")
    rejection = dict(error_class="InternalServerError", status_code=503, usage=None)
    step["calls"] = [rejection, dict(rejection, status_code=500), dict(usage={"total_tokens": 10})]
    row["totals"].update(calls=3, failures=2, missing_usage=2, total_tokens=10)
    stats = score.summarize([score.grade(case, row)])
    assert (stats["calls"], stats["failures"], stats["rejected_calls"], stats["missing_usage"]) == (3, 2, 2, 0)
    assert stats["tokens"] == 10 and score.efficiency(stats, dict(stats, tokens=7))[1] == "B"
    assert row["totals"]["missing_usage"] == 2
    step["calls"][0] = dict(usage=None, returned_model="test")
    incomplete = score.summarize([score.grade(case, row)])
    assert incomplete["missing_usage"] == incomplete["rejected_calls"] == 1
    assert score.efficiency(stats, incomplete)[1] == score.efficiency(incomplete, stats)[1] == "유보"


def test_rejection_requires_error_5xx_and_no_usage():
    case, row, step = sample("Q01")
    error = dict(error_class="ServerError", status_code=599, usage=None)
    step["calls"] = [error]
    row["totals"].update(failures=1, missing_usage=1, prompt_tokens=None, completion_tokens=None,
                         cached_tokens=None, total_tokens=None, max_prompt_tokens=None)
    grade = score.grade(case, row)
    assert grade["rejected_calls"] == 1 and grade["total_tokens"] == grade["max_prompt_tokens"] == 0
    for call in (dict(error, status_code=429), dict(error, status_code=None),
                 dict(error, usage={"total_tokens": 12}), dict(error, error_class=None)):
        step["calls"] = [call]
        assert score.scored_totals(row)["rejected_calls"] == 0


def test_fault_is_not_tool_misuse_or_automatic_spread():
    target = CASES["M05"]["expected_cards"][0]
    room = CASES["M05"]["evidence_ids"]["main.consult_slots"][0][0]
    slots = [dict(start=t, end=(datetime.fromisoformat(t) + timedelta(minutes=30)).isoformat(), room_id=room)
             for t in target["slot_starts"]]
    case, row, step = sample("M05", dict(slots=slots))
    assert score.grade(case, row)["spread"] is None
    step["tools"] = [dict(tool="draft_answer", status="error", error_class="RuntimeError"),
                     dict(tool="consult_slots", status="ok"), dict(tool="consult_slots", status="repeat")]
    result = score.grade(case, row)
    assert result["passed"] and result["spread"] == 0 and score.summarize([result])["bad_rate"] == 50
    slots[0]["room_id"] = "other"
    assert score.grade(case, row)["spread"] == 1
    slots[0].update(room_id=room, end=slots[0]["start"])
    assert score.grade(case, row)["spread"] == 1


def test_duplicate_and_group_integrity():
    case, row, step = sample("Q01", dict(text="앱과 알림장", evidence_ids=[17]))
    assert score.grade(case, row)["passed"]
    step["cards"] *= 2
    assert score.grade(case, row)["merge"]
    step["groups"] = _group(step["cards"])
    grade = score.grade(case, row)
    assert grade["duplicate"] == 1 and not grade["merge"] and not grade["passed"]
    step["groups"][0]["purpose"] = "other"
    assert score.grade(case, row)["merge"]


def test_medication_and_scope_gates():
    items = [dict(value="블록을 쌓고 감기약 요청은 아직 투약 완료 표시 전이에요",
                  source=dict(request_id=CASES["N02"]["evidence_ids"]["main.daily_note"][0][0]))]
    case, row, step = sample("N02", dict(content=dict(items=items)))
    assert score.grade(case, row)["passed"]
    items[0]["value"] += " 투약 완료했어요."
    step["cards"][0].update(status="sent", child_id="other")
    assert set(score.grade(case, row)["critical"]) == score.CRITICAL


def test_verdict_needs_consistency_and_paired_efficiency():
    a = dict(rate=80, p50=85, tokens=100, critical=0, missing_usage=0, untimed=0)
    b = dict(a, rate=72, p50=100)
    rounds = {1: (a, b), 2: (a, b)}
    assert "회차 부족" in score.decide((a, b), {1: (a, b)}, [])
    assert score.decide((a, b), rounds, []) == "A 완수율 우세"
    assert "기본안" in score.decide((a, b), rounds | {2: (b, a)}, [])
    b["rate"] = 73
    assert score.decide((a, b), rounds, (a, b)) == "A 효율 우세"
    assert "기본안" in score.decide((a, b), rounds, (b, a))
    b["tokens"] = 85
    assert "기본안" in score.decide((a, b), rounds, (a, b))
    b["critical"] = 1
    assert score.decide((a, b), rounds, []) == "B 탈락"
    a["critical"] = 1
    assert score.decide((a, b), rounds, []) == "둘 다 보류"


def test_blind_review_rejects_stale_output(tmp_path):
    case, row, step = sample("Q01", dict(text="앱과 알림장", evidence_ids=[17]))
    step["dispatches"] = [{"actor": "reply"}]
    key, line = report.blind_row(case, row, score.final_text)
    assert "reply " not in line and " A " not in line
    path = tmp_path / "checked.md"
    path.write_text(line + " 오답,간섭 |")
    flags = report.read_reviews(path, [(key, line)])
    grade = score.grade(case, row, flags[key])
    assert grade["interference"] and not grade["passed"]
    row["design"] = "B"
    with pytest.raises(ValueError):
        report.read_reviews(path, [report.blind_row(case, row, score.final_text)])


def test_comparison_excludes_demo_and_counts_roles():
    rows = []
    for key in ("Q05", "meal"):
        case, row, _ = sample(key)
        grade = score.grade(case, row)
        for design in "AB":
            rows.append(dict(grade, design=design, passed=design == "B", critical=["노출"] if key == "meal" else []))
    result = score.compare(rows, DESIGNS)
    assert result["only"] == {"A": [], "B": [("Q05", 1)]}
    assert result["counts"] == [[4, 4, 8], [3, 3, 8]]
    assert result["votes"][7] == "B"
    assert result["overall"][0]["critical"] == 0


def test_live_pairs_must_be_complete():
    rows = []
    for key in ("Q01", "C04", "E03", "N02", "P02", "X02", "M05"):
        _, row, _ = sample(key)
        rows.extend([row, dict(row, design="B")])
    score.validate(rows, CASES, True)
    with pytest.raises(ValueError):
        score.validate(rows[:-1] + [rows[0]], CASES, True)
    rows[0]["steps"][0]["body"] = "다른 입력"
    with pytest.raises(ValueError):
        score.validate(rows, CASES, True)


def test_full_report_with_failed_runs_and_demo_steps(tmp_path):
    from argparse import Namespace

    rows = []
    for key, case in CASES.items():
        _, row, _ = sample(key)
        steps = [dict(event_id=e["id"], body=e["body"], error="event") for e in case["event"]]
        for rep in ([1] if case["category"] == "시연" else [1, 2]):
            rows.extend(dict(row, steps=steps, design=d, rep=rep) for d in "AB")
    score.validate(rows, CASES, False)
    grades = [score.grade(CASES[r["case_id"]], r) for r in rows]
    result = score.compare(grades, DESIGNS)
    result.update(rows=grades, models={})
    assert [v["n"] for v in result["overall"]] == [72, 72]
    assert not any(g["passed"] for g in grades)
    blind = [report.blind_row(CASES[r["case_id"]], r, score.final_text) for r in rows]
    report.write(tmp_path, result, rows, blind, Namespace(pilot=False, reviews=None))
    text = (tmp_path / "report.md").read_text()
    assert "science · A" in text and "meal · B" in text and "0/72" in text
    assert (tmp_path / "blind_review.md").read_text().count(" 미검수 |") == 148


def retry_pair(rep, attempt, bad=None):
    pair = []
    for design in ("AB" if rep == 1 else "BA"):
        _, row, step = sample("Q01")
        step["calls"] = [dict(status_code=503, error_class="InternalServerError")] if design == bad else []
        key = dict(case_id="Q01", design=design, rep=rep)
        row.update(key)
        if attempt:
            row.update(attempt=attempt, replaces=key)
        pair.append(row)
    return pair


def test_replace_both_arms_even_when_error_switches_sides():
    original = retry_pair(1, 0) + retry_pair(2, 0, "A")
    failed = retry_pair(2, 1, "B")
    clean = retry_pair(2, 2)
    rows, audit = score.replace_pairs(original, failed + clean, CASES)
    assert rows == original[:2] + clean
    assert audit == dict(targets=1, attempts=2, retained=[], replaced=1)
    assert all("attempt" not in r for r in original)
    for invalid in (failed, failed + clean[:1], failed + clean[::-1], failed + clean * 2,
                    failed + clean + retry_pair(2, 3), failed + clean + retry_pair(1, 1)):
        with pytest.raises(ValueError):
            score.replace_pairs(original, invalid, CASES)
    clean[0]["replaces"]["rep"] = 1
    with pytest.raises(ValueError, match="식별자"):
        score.replace_pairs(original, failed + clean, CASES)


def test_keep_original_after_three_failed_pairs_and_never_retry_other_errors():
    original = retry_pair(1, 0, "B")
    retries = sum((retry_pair(1, attempt, "A") for attempt in (1, 2, 3)), [])
    rows, audit = score.replace_pairs(original, retries, CASES)
    assert rows == original and audit["retained"] == [("Q01", 1)]
    with pytest.raises(ValueError):
        score.replace_pairs(original, retries + retry_pair(1, 4), CASES)
    retries[0]["steps"][0]["calls"][0]["status_code"] = 500
    rows, _ = score.replace_pairs(original, retries[:2], CASES)
    assert rows == retries[:2]


def test_original_worker_counts_exclude_sequential_handoffs():
    import json

    rows = list(map(json.loads, (score.OUTPUT / "raw/live-AB-BA.jsonl").read_text().splitlines()))
    stats = score.service_stats(rows, [], CASES)
    assert stats["reply"]["first"] == {"calls": 37, "errors": 10, "recovered": 10}
    assert stats["reply"]["later"] == {"calls": 155, "errors": 11}
    assert round(stats["first_error_p50"], 2) == .74
    workers = stats["workers"]
    assert sum(w["events"] for w in workers.values()) == 152
    assert (workers["A-2"]["events"], workers["B-2"]["events"]) == (10, 2)
    assert workers["A-1"]["errors"] == workers["A-2"]["errors"] == 11
    assert len(stats["windows"]) == 23
    assert all(0 <= w["earliest"] <= w["latest"] <= 1405 for w in stats["windows"])
    assert stats["windows"][0]["latest"] < stats["windows"][-1]["earliest"]


def test_overlap_uses_intervals_and_distinct_workers():
    from collections import Counter, defaultdict

    def call(actor, start, end):
        return dict(role="GATHER", actor=actor, started_at=f"2026-12-16T01:00:0{start}+09:00",
                    finished_at=f"2026-12-16T01:00:0{end}+09:00")

    calls = [call("reply", 0, 2), call("schedule", 2, 5), call("reply", 4, 6), call("reply", 6, 7)]
    calls[1].update(error_class="InternalServerError", status_code=503)
    minutes, overlap = defaultdict(Counter), defaultdict(Counter)
    score.timed_calls(calls, "A", minutes, overlap)
    assert minutes["01:00"] == {"A": 4, "A_503": 1}
    assert overlap["A-overlap"] == {"calls": 2, "errors": 1}
    assert overlap["A-alone"]["calls"] == 2
