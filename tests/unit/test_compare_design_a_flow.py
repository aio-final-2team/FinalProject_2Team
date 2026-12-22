"""설계 A 사건 실행과 감독·일꾼 경계를 복원 DB 및 대본으로 확인해요."""

import json
import shutil
from functools import partial
from threading import Barrier
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from agents.compare.design_a import DESIGN, events
from agents.compare.design_a.ports import Event
from agents.compare.design_a.supervisor import supervise
from tests.unit import test_compare_design_a_events as installed
from tests.unit.test_compare_design_a_tools import PARENT, STAFF
from tools.eval_compare import env, run

restored = installed.engine
DONE = {"done": True}


def model(reply):
    return lambda role, calls: SimpleNamespace(json=lambda system, user: reply(json.loads(user)))


def call(name, **args):
    return {"tool": name, "args": args}


def test_parent_classification_filters_only_blocked_job_and_urgent_stops_everyone(monkeypatch):
    if not shutil.which("docker") or not env.template_ready(installed.SEED):
        pytest.skip("비교용 150건 시드가 필요해요")
    monkeypatch.setattr(env, "restore", partial(env.restore, installed.SEED))
    parent, confirm, _ = run.demos()[1]["event"]
    proposals = iter([{"out_of_scope_kind": "other_family"}, {"risk_level": "uncertain"},
                      {"risk_level": "uncertain"}, {"urgency": "urgent"}])

    def reply(data):
        if "request_type" in data:
            return next(proposals)
        if "instruction" in data:
            return {"jobs": ["inquiry"]}
        return [call("consult_slots", date="2026-12-10"), call("write_card", kind="consult_slots", payload={}),
                call("report_to_supervisor", needed="inquiry", reason="재검토"), DONE][data["step"] - 1]

    case = dict(id="flow", event=[parent, confirm, dict(parent, id="urgent"), dict(parent, id="bad", scope={})])
    row = DESIGN.run_case(case, fixtures=env, model_factory=model(reply))
    first, human, urgent, invalid = row["steps"]
    assert first["body"] == parent["body"] and len(first["holds"]) == 2 and len(first["escalations"]) == 1
    assert first["dispatches"] == [{"actor": "schedule", "jobs": ["consultation"], "end": "done"}]
    assert not first["handoffs"] and not first["failures"]
    assert human["selected"] == first["cards"][0]["draft"]["slots"][0] and "calls" not in human
    assert urgent["escalations"] and not urgent["dispatches"] and not urgent["holds"]
    assert invalid == {"event_id": "bad", "error": "event", "failures": ["ValueError"]}
    assert row["totals"]["calls"] == row["totals"]["missing_usage"] == 9
    assert row["seconds"] >= 0 and row["totals"]["failures"] == 1

    def unavailable():
        raise RuntimeError("연결 상세 정보")

    monkeypatch.setattr(env, "restore", unavailable)
    failed = DESIGN.run_case(case, fixtures=env, model_factory=model(reply))
    assert failed["seconds"] is None and failed["steps"] == [{"error": "case", "failures": ["RuntimeError"]}]


def test_parallel_owners_keep_sibling_after_tool_failure_and_retry_done_twice(restored):
    barrier = Barrier(2, timeout=5)

    def reply(data):
        if data["step"] == 1:
            barrier.wait()
        job, = data["jobs"]
        if job == "consultation":
            return call("consult_slots", date="2026-12-10")
        if job == "consult_prep":
            return DONE if data["history"] else call("write_card", kind="director_report", payload={"text": "준비"})
        if data["step"] > 1:
            assert data["context"]["remaining"] == ["pickup"]
        return DONE

    event = Event("parallel", "[TEST]", triggers=("consultation", "consult_prep", "pickup"))
    step = supervise(event, STAFF, restored, model(reply), fail_tool="consult_slots")
    assert step["failures"] == ["consult_slots:RuntimeError"] and not step["escalations"]
    assert step["tools"][0]["status"] == "error" and step["tools"][0]["tool"] == "consult_slots"
    assert len(step["holds"]) == len(step["cards"]) == 1
    assert len(step["calls"]) == 6 and step["fallbacks"] == [{"kind": "unfinished", "remaining": ["pickup"]}]
    with restored.connect() as conn:
        assert dict(conn.execute(text("SELECT job,status FROM design_a.dispatch")).all()) == {
            "consultation": "failed", "consult_prep": "done", "pickup": "open"}


def test_staff_reports_cross_owners_once_and_step_budget_is_per_assignment(restored):
    def reply(data):
        if "instruction" in data:
            return {"jobs": ["event_check"] if "body" in data["instruction"] else
                    ["event_check", "consult_prep", "correction", "correction"]}
        if data["jobs"] == ["event_check"]:
            if data["step"] == 2:
                assert data["context"]["remaining"] == ["event_check"]
            return [DONE, call("event_check", query="과학관")][data["step"] - 1]
        pytest.fail("충돌 보고를 넘기면 답변 담당이 점검 근거로 정정안을 작성해야 해요")

    events.apply_action(restored, "notice_shift", STAFF, [])
    step = supervise(Event("staff", "[TEST]"), STAFF, restored, model(reply))
    assert [t["tool"] for t in step["tools"]] == ["event_check", "schedule_read", "draft_answer"]
    assert len(step["holds"]) == len(step["reports"]) == len(step["cards"]) == 1
    assert step["cards"][0]["draft"]["evidence_ids"]
    assert step["handoffs"] == [{"event_id": "staff", "from": "schedule", "to": "reply", "job": "correction"}]
    assert step["groups"][0]["purpose"] == "correction" and step["groups"][0]["card_indices"] == [0]
    assert len(step["dispatches"]) == 2 and not step["failures"]
    for count, limit in ((1, 8), (2, 16), (4, 24)):
        jobs = ("consultation", "consult_prep", "consult_summary", "event_check")[:count]
        event = Event(f"repeat-{count}", "[TEST]", triggers=jobs)
        result = supervise(event, STAFF, restored, model(lambda data: call("open_cards")))
        assert len(result["calls"]) == limit and result["failures"] == ["step_limit"]
        assert [t["status"] for t in result["tools"]] == ["irrelevant"] + ["repeat"] * (limit - 1)


def test_denied_read_returns_to_worker_and_notice_skips_drafting(restored):
    def reply(data):
        if "request_type" in data:
            return {"intent": "notice", "risk_level": "normal"}
        if data["jobs"] == ["complaint"]:
            history = data["history"]
            if history and len(history) <= 3:
                result = history[-1]["result"]
                assert result["error"] == "PermissionError" and "report_to_supervisor" not in result["message"]
            return [call("documents", doc_type="schedule", query="[TEST]"), call("child_records"), call("daily_notes"),
                    call("write_card", kind="needs_info", payload={"text": "[TEST] 민원"}), DONE][len(history)]
        return DONE if data["history"] else call("write_card", kind="reply_draft", payload={"text": "[TEST] 문의"})

    mixed = Event("mixed", "[TEST]", request_types=("complaint", "inquiry"))
    step = supervise(mixed, PARENT, restored, model(reply))
    assert step["failures"] == ["documents:PermissionError", "child_records:PermissionError", "daily_notes:PermissionError"]
    assert all(t["status"] == "error" and t["error_class"] == "PermissionError" for t in step["tools"][:3])
    assert not (step["holds"] or step["escalations"] or step["reports"] or step["fallbacks"])
    assert [c["kind"] for c in step["cards"]] == ["needs_info", "reply_draft"]
    with restored.connect() as conn:
        assert dict(conn.execute(text("SELECT job,status FROM design_a.dispatch")).all()) == {
            "complaint": "done", "inquiry": "done"}
    notice = supervise(Event("notice", "[TEST]", request_types=("inquiry",)), PARENT, restored, model(reply))
    assert not (notice["cards"] or notice["tools"] or notice["failures"] or notice["fallbacks"])
    assert not notice["holds"] and not notice["escalations"]


def test_other_owners_tool_prompts_handoff_and_completed_cards_stay_single(restored):
    def reply(data):
        if "instruction" in data:
            return {"jobs": [data["instruction"]["needed"]]}
        history = data["history"]
        extra = call("write_card", kind="reply_draft", payload={"text": "[TEST]", "purpose": "추가"})
        if len(history) >= 2:
            assert "write_card" not in {t["name"] for t in data["tools"]}
            assert data["context"]["saved_card"] in {"needs_info", "consult_slots"}
        if data["jobs"] == ["photo"]:
            if len(history) == 1:
                denied = history[0]["result"]
                assert denied["error"] == "PermissionError" and "report_to_supervisor" in denied["message"]
            return [call("consult_slots", date="2026-12-10"), call("photo_results"), extra,
                    call("report_to_supervisor", needed="consultation", reason="[TEST]"), DONE][len(history)]
        if len(history) < 2:
            spec = next(t for t in data["tools"] if t["name"] == "write_card")
            assert ("consult_slots" in spec["args"]["properties"]["kind"]["enum"]) == bool(history)
        return [call("consult_slots", date="2026-12-10"), call("write_card", kind="consult_slots", payload={}),
                extra, DONE][len(history)]

    step = supervise(Event("handoff", "[TEST]", triggers=("photo",)), STAFF, restored, model(reply))
    assert step["failures"] == ["consult_slots:PermissionError"]
    assert step["tools"][0]["status"] == "error" and not step["holds"] and not step["escalations"]
    assert [t["status"] for t in step["tools"] if t["tool"] == "write_card"] == ["irrelevant", "ok", "irrelevant"]
    assert step["handoffs"] == [{"event_id": "handoff", "from": "photo", "to": "schedule", "job": "consultation"}]
    assert [c["kind"] for c in step["cards"]] == ["needs_info", "consult_slots"]
    with restored.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM design_a.cards WHERE event_id='handoff'")) == 2
