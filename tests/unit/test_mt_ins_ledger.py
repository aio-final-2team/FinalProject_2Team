"""[TEST] 실제 Git 자료와 오프라인 GitHub 표본으로 운영 명령의 분모를 고정한다."""

import json
from datetime import date

SECRET = "[TEST] 응답·검토 본문"


def test_github_counts():
    from tools.insights.team_ledger import github

    rows = [{"number": i, "mergedAt": "2026-12-06T02:00:00Z", "title": title,
             "body": "## WBS 작업\n- T 번호:\n## 연결 이슈\nCloses #\n" + SECRET,
             "closingIssuesReferences": issues} for i, title, issues in [
                 (1, "T01", []), (2, "T010", []), (3, "", [{"number": 4, "title": "[T01]"}])]]
    timeline = [{"event": "review_requested", "created_at": "2026-12-06T01:00:00Z",
                 "requested_reviewer": {"login": "old"}},
                {"event": "review_request_removed", "created_at": "2026-12-06T01:01:00Z",
                 "requested_reviewer": {"login": "old"}},
                {"event": "review_requested", "created_at": "2026-12-06T01:01:05Z",
                 "requested_reviewer": {"login": "new"}},
                {"event": "reviewed", "submitted_at": "2026-12-06T01:05:00Z", "body": SECRET}]
    step = {"name": "Deploy with Docker Compose and run smoke check", "conclusion": "success",
            "started_at": "2026-12-06T01:00:00Z", "completed_at": "2026-12-06T01:02:30Z"}
    run = {"name": "Deploy to test", "run_id": 44, "steps": [step]}
    data = github({"prs": rows, "timeline": {"1": timeline}, "jobs": [run], "accepted": ["T01"]},
                  {"T01": {}, "T02": {}}, date(2026, 12, 6))
    assert data[90]["unlinked_count"] == 1 and data[90]["prs"][2]["issues"] == [4]
    assert data[93][0]["reassigned"] and data[93][0]["wait_seconds"] == 300
    assert data[234][0]["seconds"] == 150 and data[234][0]["environment"] == "test"
    assert (data[252]["total"], data[252]["merged"], data[252]["verified"]) == (2, 1, 1)
    assert SECRET not in str(data)


def test_only_matching_test_sets_and_actual_failures():
    from tools.insights.team_ledger import regression

    runs = [dict(sha="abc", suite="s1", flag=flag, id=i, cases={"T50": {"q": verdict, "u": None}})
            for i, (flag, verdict) in enumerate([(True, "failed"), (False, "passed")])]
    groups, pairs = regression(runs)
    assert groups[0]["failed"] == 1 and groups[0]["executed"] == 1 and groups[0]["total"] == 2
    assert pairs[0]["before"] == 1 and pairs[0]["after"] == 0
    for change in (dict(sha="def"), dict(suite="s2"), dict(cases={"T50": {"z": "passed"}})):
        assert not regression([runs[0], runs[1] | change])[1]
    assert not regression([runs[0], runs[1] | {"cases": {"T50": {"q": None, "u": "passed"}}}])[1]
    assert SECRET not in str(groups)


def test_git_evidence():
    from tools.insights.team_ledger import report

    data = report()
    assert set(data) == {89, 90, 92, 93, 94, 95, 96, 110, 149, 234, 235, 252, 253, 254, 255, 257, 266, 267, 270}
    assert data[90]["unlinked_count"] is None and data[252]["merged"] is None
    assert data[252]["total"] >= 80 and data[253]["T01"]["days"] == 3
    assert data[95]["T50"]["start"] and data[96][0]["task"] == "T60"
    assert data[94]["P1"]["public"] is None and data[270]["P1"]["passed"] == 0
    assert data[89][0]["distinct_roles"] == 4
    assert data[110][0]["urgent_total"] == 15 and data[110][0]["missed_model"] == 0
    assert data[149]["verified"] > data[149]["training"] > 0
    assert {s["family"] for s in data[254]} == {"team", "bfcl"}
    assert all(s["total"] >= 30 for s in data[254])
    assert any(s["tools"] and s["total"] > 1 for s in data[255])
    assert {x["design"] for x in data[257]["limits"]} == {"A", "B"}
    assert sum(x["blocked"] for x in data[266] if x["send_attempts"]) == 3
    assert all(x["blocked"] is None for x in data[266] if not x["send_attempts"])
    assert data[267]["SEC-01"]["mode"] is None and data[267]["MA-02"]["mode"] == "live"
    raw = json.dumps(data, ensure_ascii=False)
    assert all(value not in raw for value in (SECRET, "색종이 접기", "teacher01", "가온", "system_prompt"))


def test_stopwatch(monkeypatch):
    from tools.insights import note_timer

    monkeypatch.setattr("builtins.input", lambda *args: SECRET)
    monkeypatch.setattr(note_timer, "monotonic", iter([9.1, 24.1, 25.1, 32.1]).__next__)
    measured = note_timer.measure("manual")
    assert measured == {"first": "manual", "manual_seconds": 15, "ai_seconds": 7, "saved_seconds": 8}
    assert SECRET not in str(measured)


def test_qa_table_and_unobserved_roles():
    from tools.insights.ledger_evaluations import stages
    from tools.insights.team_ledger import qa

    rows = qa("""| ID | 판정 | 시연 | 비고 |
| Q01~Q03 | | | |
| P1 | PASS | 넣음 | [TEST] 응답·검토 본문 |
| P2 | 보류 | 뺌 | |
| Q04 | 재확인 | | |
""", False)
    assert rows[94]["P1"] == dict(passed=True, public=True, build_flag=False)
    assert rows[94]["P2"]["public"] is False
    assert rows[270]["Q02"]["unknown"] == 1 and rows[270]["Q04"]["rechecked"] == 1
    stage, = stages([dict(stage="CI", passed=False, body=SECRET)])
    assert stage["distinct_roles"] is None and stage["missing_roles"] == 1
    versions = list(stages([dict(stage="CI", version=v, roles=["note"], passed=True) for v in ("v1", "v2")]))
    assert len(versions) == 2 and all(row["total"] == 1 for row in versions)
    assert SECRET not in str((rows, stage))


def test_weekly_snapshot_and_unexecuted_run():
    from tools.insights.team_ledger import github, planning, review

    wbs = "| D26 보류 | T60→T59 순서 |"
    holds = [{"task": "T60", "date": "2026-12-01", "held": True},
             {"task": "T60", "date": "2026-12-08", "held": False}]
    day = date(2026, 12, 6)
    assert planning(wbs, [], holds, day)[96][0]["days"] == 5
    data = github({"prs": [{"number": 1, "mergedAt": "2026-12-06T15:00:00Z", "body": SECRET}],
                   "jobs": [{"name": "Deploy to test", "run_id": 13, "steps": [
                       {"number": 1, "name": "Configure SSH", "conclusion": "failure"}]}]}, {}, day)
    assert not data[90]["prs"] and data[234][0]["failed_step"] == 1 and data[234][0]["seconds"] is None
    assert review([])["wait_seconds"] is None and SECRET not in str(data)


def test_reviewer_change_uses_request_window():
    from tools.insights.team_ledger import github, review

    events = [
        {"event": "review_requested", "created_at": "2026-12-01T02:10:00Z", "requested_reviewer": {"login": who}}
        for who in ("a", "b")
    ]
    events += [{"event": "review_request_removed", "created_at": "2026-12-01T02:20:00Z",
                "requested_reviewer": {"login": "b"}},
               {"event": "reviewed", "submitted_at": "2026-12-04T12:10:00Z", "body": SECRET}]
    assert review(events)["reassigned"] is False
    data = {"prs": [dict(number=1, mergedAt="2026-12-05T02:00:00Z", title="T01", closingIssuesReferences=[])],
            "timeline": {"1": events}}
    history = [(f"2026-12-0{i}", {"T01": {"reviewer": who}}) for i, who in [(1, "a"), (3, "b")]]
    waits = github(data, {"T01": {}}, date(2026, 12, 6), history)[93]
    assert waits[0]["reassigned"] is True and SECRET not in str(waits)


def test_risk_versions_and_urgent_denominator(monkeypatch, tmp_path):
    from tools.insights import ledger_evaluations

    monkeypatch.setattr(ledger_evaluations, "EVAL", tmp_path)
    root = tmp_path / "risk"
    root.mkdir()
    base = dict(id="urgent_case", director_handoff=True, teacher_card=False,
                model_risk={"risk_level": "urgent"}, final_risk={"risk_level": "urgent"},
                code_changed={"changed": False}, body=SECRET)
    for index in range(2):
        (root / f"{index}_risk_stages.json").write_text(json.dumps(dict(
            settings={"prompt_version": "p1"},
            results=[base, dict(base, id="normal_case"), dict(base, prompt_version="p2", model_risk={"risk_level": "low"})]
        )))
    one, two = ledger_evaluations.risks()
    assert one["urgent_total"] == 2 and one["rate_model"] == 0
    assert two["prompt_version"] == "p2" and two["rate_model"] == 1 and two["rate_final"] == 0
    assert SECRET not in str([one, two])


def test_missing_start_is_unknown():
    from tools.insights.team_ledger import planning

    def task(**fields):
        return dict(optional=True, required=False, owners={"a"}, state="완료", start="", due="", end="", **fields)

    source = "| T01 | [선택] 작업 | | a | b | | | | | | | 완료 | | | | |"
    data = planning(source, [("2026-12-01", {"T01": task()})], [], date(2026, 12, 6))
    assert data[95]["T01"] == dict(start=None, delayed=None, count=None)


def test_source_evidence_without_execution_kind_is_unknown(monkeypatch, tmp_path):
    from tools.insights import ledger_evaluations
    from tools.insights.team_ledger import tables

    monkeypatch.chdir(tmp_path)
    root = tmp_path / "Docs/Step4/T47_실행증거"
    root.mkdir(parents=True)
    (root / "README.md").write_text("| MA-01 | | run.json | |\n| MA-02 | | missing.json | |")
    (root / "run.json").write_text(json.dumps(dict(cases=[dict(**{"pass": True}, body=SECRET)])))
    data = ledger_evaluations.evidence(tables)
    assert data["MA-01"]["mode"] is None and data["MA-01"]["passed"] == 1
    supplied = ledger_evaluations.evidence(tables, {"MA-01": "mock", "MA-02": "live"})
    assert supplied["MA-01"]["mode"] == "mock" and supplied["MA-02"]["mode"] is None
    assert ledger_evaluations.evidence(tables, {"MA-01": SECRET})["MA-01"]["mode"] is None
    assert SECRET not in str(data)
