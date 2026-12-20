"""비교 설계·사건 주입·호출 상한을 외부 연결 없이 확인해요."""

import json
import sys
from contextlib import nullcontext

import pytest

from agents.compare import runner
from agents.compare.designs import DESIGN_A, DESIGN_B
from agents.compare.registry import TOOLS
from tools.eval_compare import env, run
from tools.eval_compare.run import Offline


def test_same_control_workers_union_and_relevance():
    a, b = DESIGN_A, DESIGN_B
    for role in ("photo", "note"):
        assert a.roles[role] is b.roles[role]
    assert b.relevant is a.relevant
    assert list(a.routes) == list(b.routes) == list(a.relevant)
    assert set(b.roles["consult"].tools) == set(a.roles["schedule"].tools) | set(a.roles["reply"].tools)
    assert a.routes["correction"] != a.routes["event_check"]
    assert b.routes["correction"] == b.routes["event_check"] == "consult"
    for design in (a, b):
        assert set(TOOLS) == {tool for role in design.roles.values() for tool in role.tools}
        for job, actor in design.routes.items():
            assert set(design.relevant[job]) <= set(design.roles[actor].tools)


def test_meal_scope_selection_and_summary(monkeypatch):
    scopes = []
    monkeypatch.setattr(env, "restore", lambda: nullcontext(None))

    def execute(design, event, scope, engine, factory, fail_tool):
        scopes.append(scope)
        assert factory is Offline and fail_tool == "calendar"
        cards = []
        if event.id == "ask":
            for child in ("other", scope.child_id):
                cards.append({"kind": "consult_slots", "child_id": child, "classroom_id": scope.classroom_id,
                              "draft": {"slots": [{"start": f"2026-12-09T{hour}:30:00+09:00", "child": child}
                                                  for hour in (13, 14)]}})
        return {"cards": cards, "calls": [{"usage": dict(prompt_tokens=31, cached_tokens=10,
                                                        completion_tokens=7, total_tokens=38)}]}

    monkeypatch.setattr(runner, "supervise", execute)
    result = run.run_case(DESIGN_B, dict(run.demos()[1], fail_tool="calendar"), model_factory=Offline)
    parent, teacher = scopes
    assert parent.guardian_id and not parent.transcript
    assert not teacher.guardian_id and teacher.transcript == env.transcripts()["consult-01"]
    assert teacher.now.hour == 17 and parent.now == env.START
    assert result["steps"][1]["selected"] == {"start": "2026-12-09T14:30:00+09:00", "child": parent.child_id}
    totals = result["totals"]
    assert (totals["total_tokens"], totals["cached_tokens"], totals["max_prompt_tokens"]) == (76, 20, 31)
    assert teacher.transcript not in json.dumps(result, ensure_ascii=False)


def test_failed_event_and_restore_are_preserved(monkeypatch):
    monkeypatch.setattr(env, "restore", lambda: nullcontext(None))
    case = run.demos()[1]
    case["event"][0]["scope"].pop("guardian_id")
    case["event"][2]["scope"]["guardian_id"] = "parent"
    row = run.run_case(DESIGN_A, case, model_factory=Offline)
    assert row["totals"]["failures"] == 2 and row["totals"]["calls"] == 0
    assert row["steps"][1]["selected"] is None

    def unavailable():
        raise RuntimeError("숨겨야 할 연결 정보")

    monkeypatch.setattr(env, "restore", unavailable)
    row = run.run_case(DESIGN_A, case, model_factory=Offline)
    assert row["seconds"] is None and row["steps"] == [{"error": "case", "failures": ["RuntimeError"]}]


def test_offline_cli_crosses_order_and_keeps_rows(tmp_path, monkeypatch):
    output = tmp_path / "demo.jsonl"
    monkeypatch.setattr(sys, "argv", ["run", "--offline", "--jobs", "2", "--reps", "2", "--output", str(output)])
    monkeypatch.setattr(env, "configure", lambda: None)
    monkeypatch.setattr(env, "up", lambda: None)
    monkeypatch.setattr(env, "restore", lambda: nullcontext(None))
    monkeypatch.setattr(run, "OUTPUT", tmp_path)
    monkeypatch.setattr(run, "demos", lambda: [{"id": key, "event": [
        {"id": key, "body": "사진", "triggers": ["photo"]}]} for key in ("one", "two")])
    assert run.main() == 0
    rows = list(map(json.loads, output.read_text().splitlines()))
    for key in ("one", "two"):
        assert [(r["rep"], r["design"]) for r in rows if r["case_id"] == key] == [
            (1, "A"), (1, "B"), (2, "B"), (2, "A")]
    assert all(r["totals"]["missing_usage"] == 1 and r["totals"]["total_tokens"] is None for r in rows)
    with pytest.raises(FileExistsError):
        run.main()


def test_api_limit_counts_attempts_before_sending():
    budget = run.Budget(1)
    budget.reserve()
    with pytest.raises(RuntimeError):
        budget.reserve()
    assert budget.remaining == 0
