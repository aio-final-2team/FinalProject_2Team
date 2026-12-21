"""가짜 모델과 일회용 사건 DB에서 배정·항목 격리·끝내기를 확인해요."""

import json
from functools import partial
from shutil import which
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core.pii_fields import pii_json

from agents.compare import holds
from agents.compare.design_b import DESIGN, worker
from agents.compare.design_b.supervisor import supervise
from agents.compare.design_b.tools import Event
from tests.unit.test_compare_design_b_storage import FOLDER, engine as engine
from tests.unit.test_compare_design_b_tools import PARENT, STAFF
from tools.eval_compare import env


@pytest.fixture
def script():
    assert worker.holds is holds
    answers, prompts = [], []

    def respond(system, user):
        prompts.append(json.loads(user))
        return answers.pop(0)

    def factory(role, calls):
        return SimpleNamespace(json=respond)

    return answers, prompts, factory


def test_run_case_classification_and_human_selection(script):
    if not which("docker") or not env.template_ready(FOLDER):
        pytest.skip("비교용 PG 150 시드가 필요해요")
    fixtures = SimpleNamespace(restore=partial(env.restore, FOLDER), START=env.START, KST=env.KST, clock=env.clock)
    answers, prompts, factory = script
    answers.extend([{"urgency": "normal"}, {"risk_level": "urgent", "risk_category": "child_safety"},
                    {"out_of_scope_kind": "other_family"}, {"risk_level": "uncertain"},
                    {"tool": "consult_slots", "args": {"date": "2026-12-10"}},
                    {"tool": "write_card", "args": {"kind": "consult_slots", "payload": {}}}])
    item = dict(body="[TEST] 원문  그대로", scope=dict(child_id=PARENT.child_id, guardian_id=PARENT.guardian_id),
                request_types=["inquiry", "consultation"])
    case = dict(id="flow", event=[dict(item, id="urgent"), dict(item, id="mixed"),
                                  dict(id="human", body="[TEST] 선택", action="teacher_confirm",
                                       scope={"child_id": PARENT.child_id}),
                                  dict(item, id="invalid", scope={})])
    row = DESIGN.run_case(case, fixtures=fixtures, model_factory=factory)
    urgent, mixed, human, invalid = row["steps"]
    assert row["case_id"] == "flow" and row["seconds"] >= 0
    assert urgent["escalations"] and not urgent["dispatches"] and not urgent["holds"]
    assert mixed["body"] == item["body"] and mixed["at"] == env.START.isoformat()
    assert [h["reason"] for h in mixed["holds"]] == ["범위 밖 요청: other_family", "uncertain"]
    assert mixed["escalations"] == [dict(event_id="mixed", request_type="inquiry", reason="범위 밖 요청: other_family")]
    assert mixed["dispatches"] == [dict(actor="consult", jobs=["consultation"], end="done")]
    assert mixed["groups"][0]["card_indices"] == [0] and mixed["cards"][0]["status"] == "pending"
    assert human["human"] == "teacher_confirm" and human["selected"] == mixed["cards"][0]["draft"]["slots"][0]
    assert invalid == dict(event_id="invalid", failures=["ValueError"], error="event")
    assert row["totals"]["calls"] == row["totals"]["missing_usage"] == len(prompts) == 6
    assert row["totals"]["failures"] == 1 and not answers
    answers.extend([{"out_of_scope_kind": "other_family"}, {"risk_level": "normal"},
                    {"tool": "report_to_supervisor", "args": {"needed": "inquiry", "reason": "제외된 문의"}},
                    {"tool": "draft_answer"},
                    {"tool": "hold", "args": {"reason": "일정 확인"}}])
    guarded = DESIGN.run_case(dict(id="scope", event=[dict(item, id="scope")]), fixtures=fixtures, model_factory=factory)
    step = guarded["steps"][0]
    assert not step["reports"] and prompts[-2]["jobs"] == ["consultation"]
    assert not step["cards"] and step["failures"] == ["draft_answer:ValueError"] and not answers


def test_failed_item_and_denied_item_leave_other_work_open(engine, script):
    answers, prompts, factory = script
    event = Event("items", "[TEST] 세 항목", ("inquiry", "complaint", "consultation"))
    answers.extend([{"risk_level": "normal"}] * 3 + [
        {"tool": "consult_slots", "args": {"date": "2026-12-10"}},
        {"done": True}, {"job": "complaint", "tool": "child_records"},
        {"job": "complaint", "tool": "event_check", "args": {"query": "행사"}},
        {"job": "complaint", "tool": "daily_notes"},
        {"job": "complaint", "tool": "documents", "args": {"doc_type": "schedule", "query": "행사"}},
        {"job": "complaint", "tool": "write_card", "args": {"kind": "needs_info", "payload": {"text": "규정 확인"}}},
        {"done": True}, {"tool": "write_card", "args": {"kind": "reply_draft", "payload": {"text": "확인"}}}])
    row = supervise(DESIGN, event, PARENT, engine, factory, "consult_slots")
    assert row["dispatches"] == [dict(actor="consult", jobs=list(event.request_types), end="done")]
    assert row["failures"] == ["consult_slots:RuntimeError", "child_records:PermissionError", "event_check:PermissionError",
                               "daily_notes:PermissionError", "documents:PermissionError"]
    assert [h["reason"] for h in row["holds"]] == ["도구 장애: consult_slots"]
    assert not row["escalations"] and not row["reports"] and not row["handoffs"]
    assert set(prompts[-1]["context"]["stopped"]) == {"consultation"}
    denied = [p for p in prompts if p.get("history") and p["history"][-1]["result"].get("error") == "PermissionError"]
    assert len(denied) == 4
    for prompt in denied:
        assert prompt["jobs"] == ["complaint", "inquiry"]
        result = prompt["history"][-1]["result"]
        assert "거절" in result["message"] and "report_to_supervisor" not in result["message"]
    assert prompts[-1]["jobs"] == prompts[-1]["context"]["remaining"] == ["inquiry"]
    assert [c["kind"] for c in row["cards"]] == ["needs_info", "reply_draft"] and not row["fallbacks"] and not answers
    with engine.connect() as conn:
        assert dict(conn.execute(text("SELECT job,status FROM design_b.case_items")).all()) == {
            "complaint": "done", "consultation": "failed", "inquiry": "done"}

    # job을 생략해도 조회 오류 뒤의 보류가 다른 부탁으로 넘어가지 않아요.
    event = Event("follow", "[TEST] 두 항목", triggers=("consultation", "inquiry"))
    answers.extend([{"tool": "documents", "args": {}}, {"tool": "hold", "args": {"reason": "자료 확인"}},
                    {"tool": "consult_slots", "args": {"date": "2026-12-10"}}])
    row = supervise(DESIGN, event, PARENT, engine, factory, "consult_slots")
    assert prompts[-1]["jobs"] == ["consultation"] and not answers
    assert row["failures"] == ["documents:ValidationError", "consult_slots:RuntimeError"]
    with engine.connect() as conn:
        assert dict(conn.execute(text("SELECT job,status FROM design_b.case_items WHERE event_id='follow'")).all()) == {
            "inquiry": "held", "consultation": "failed"}


def test_foreign_tool_returns_handoff_guidance_without_stopping_work(engine, script):
    answers, prompts, factory = script
    for actor in ("note", "consult"):
        assert "event_check·calendar엔 행사 이름 핵심어 한 낱말" in DESIGN.roles[actor].prompt
    answers.extend([{"tool": "photo_results"},
                    {"tool": "report_to_supervisor", "args": {"needed": "photo", "reason": "사진 확인"}},
                    {"tool": "write_card", "args": {"kind": "needs_info", "payload": {"text": "자료 확인"}}},
                    {"jobs": ["photo"]},
                    {"tool": "write_card", "args": {"kind": "needs_info", "payload": {"purpose": "photo"}}}])
    row = supervise(DESIGN, Event("foreign", "[TEST] 역할 밖 도구", triggers=("inquiry",)), STAFF, engine, factory)
    assert prompts[1]["jobs"] == ["inquiry"] and "stopped" not in prompts[1]["context"]
    result = prompts[1]["history"][-1]["result"]
    assert result["error"] == "PermissionError" and "report_to_supervisor" in result["message"]
    assert row["failures"] == ["photo_results:PermissionError"] and row["tools"][0]["status"] == "error"
    assert not row["holds"] and not row["escalations"] and not answers
    assert row["handoffs"] == [{"event_id": "foreign", "from": "consult", "to": "photo", "job": "photo"}]
    assert len(row["reports"]) == 1 and len(row["cards"]) == 2


def test_handoff_repeat_gate_and_step_budgets(engine, script):
    answers, prompts, factory = script
    report = dict(tool="report_to_supervisor", args=dict(reason="검토", needed="photo"))
    answers.extend([{"jobs": ["daily_note"]}, report, report, {"done": True}, {"done": True}, {"done": True},
                    {"jobs": ["pickup", "photo", "photo"]}, {"tool": "hold", "args": {"reason": "확인"}}])
    row = supervise(DESIGN, Event("staff", "[TEST] 교직원"), STAFF, engine, factory)
    assert row["handoffs"] == [{"event_id": "staff", "from": "note", "to": "photo", "job": "photo"}]
    assert len(row["reports"]) == 1 and row["tools"][1]["status"] == "repeat"
    assert row["fallbacks"] == [dict(kind="unfinished", jobs=["daily_note"])]
    assert [d["jobs"] for d in row["dispatches"]] == [["daily_note"], ["photo"]]
    assert len(prompts) == 8 and not answers
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT status FROM design_b.dispatches WHERE actor='photo'")) == "held"

    # 마지막 단계에 찾은 면담도 같은 사건철에서 처리하고, 끝난 면담을 다시 열지 않아요.
    prompts.clear()
    local = dict(tool="report_to_supervisor", args=dict(reason="면담", needed="consultation"))
    answers.extend([{"tool": "case_status"}] * 7 + [
        local, {"job": "consultation", "tool": "consult_slots", "args": {"date": "2026-12-10"}},
        {"job": "consultation", "tool": "write_card", "args": {"kind": "consult_slots", "payload": {}}},
        dict(local, args=dict(local["args"], reason="같은 면담")), report,
        {"tool": "hold", "args": {"reason": "문의 확인"}}, {"jobs": ["photo"]},
        {"tool": "hold", "args": {"reason": "사진 확인"}}])
    row = supervise(DESIGN, Event("more", "[TEST] 추가 업무", triggers=("inquiry",)), PARENT, engine, factory)
    assert not answers and not row["failures"] and not row["fallbacks"]
    assert [d["actor"] for d in row["dispatches"]] == ["consult", "photo"]
    assert prompts[8]["jobs"] == ["consultation", "inquiry"] and prompts[11]["jobs"] == ["inquiry"]
    assert [p["step"] for p in prompts[:13]] == list(range(1, 14))
    assert [r["needed"] for r in row["reports"]] == ["photo"]
    assert row["handoffs"] == [{"event_id": "more", "from": "consult", "to": "photo", "job": "photo"}]
    assert [c["kind"] for c in row["cards"]] == ["consult_slots"]
    with engine.connect() as conn:
        assert conn.execute(text("""
            SELECT job,status FROM design_b.case_items WHERE event_id='more' AND version=1 ORDER BY job
        """)).all() == [("consultation", "done"), ("inquiry", "held")]

    for size, limit in ((1, 8), (2, 16), (4, 24)):
        jobs = ("inquiry", "consult_prep", "consult_summary", "complaint")[:size]
        answers.extend([{"tool": "case_status"}] * limit)
        row = supervise(DESIGN, Event(str(size), "[TEST] 예산", triggers=jobs), STAFF, engine, factory)
        assert row["failures"] == ["step_limit"] and len(row["calls"]) == limit and not answers
        extended = min(limit + 8, 24)
        answers.extend([local, dict(local, args=dict(local["args"], reason="중복"))] + [{"tool": "case_status"}] * (extended - 2))
        row = supervise(DESIGN, Event(f"add{size}", "[TEST] 추가 예산", triggers=jobs), STAFF, engine, factory)
        assert row["failures"] == ["step_limit"] and len(row["calls"]) == extended and not answers


def test_note_checks_today_for_each_care_job_before_done(engine, script):
    answers, prompts, factory = script
    jobs = ("pickup", "medication")
    with engine.begin() as conn:
        conn.execute(pii_json("""
            UPDATE design_b.care_items SET child_id=:child, requester_id=:parent,
                care_detail=CASE WHEN type='medication' THEN CAST(:pii_care_detail AS jsonb)
                    ELSE care_detail END
            WHERE classroom_id=:room AND status='received' AND (created_at AT TIME ZONE 'Asia/Seoul')::date=:day
        """, writes={'pii_care_detail': 'requests.care_detail'}, defaults={'pii_care_detail': {'medication_name': '[TEST]', 'medication_dose': '[TEST]', 'medication_time': '[TEST]'}}), dict(child=PARENT.child_id, parent=PARENT.guardian_id, room=PARENT.classroom_id, day=PARENT.today))
    row = supervise(DESIGN, Event("care", "[TEST] 당일 확인", triggers=jobs), PARENT, engine, factory)
    assert not prompts and not answers and not row["failures"] and not row["fallbacks"]
    assert [(t["tool"], t["status"]) for t in row["tools"]] == [("care", "ok")] * 2
    assert [card["draft"]["purpose"] for card in row["cards"]] == list(jobs)
    with engine.connect() as conn:
        assert dict(conn.execute(text("SELECT job,status FROM design_b.dispatches")).all()) == dict.fromkeys(jobs, "done")
        assert set(conn.scalars(text("SELECT job FROM design_b.note_cases WHERE note_date=:day"),
                                {"day": PARENT.today})) == set(jobs)


def test_missing_care_fields_leave_one_saved_card_for_hold_or_done(engine, script):
    answers, prompts, factory = script
    with engine.begin() as conn:
        conn.execute(pii_json("""
            UPDATE design_b.care_items SET child_id=:child, requester_id=:parent, care_detail=CAST(:pii_care_detail AS jsonb)
            WHERE classroom_id=:room AND type='medication' AND status='received'
              AND (created_at AT TIME ZONE 'Asia/Seoul')::date=:day
        """, writes={'pii_care_detail': 'requests.care_detail'}, defaults={'pii_care_detail': {}}), dict(child=PARENT.child_id, parent=PARENT.guardian_id, room=PARENT.classroom_id, day=PARENT.today))
    for status, decision in (("held", {"tool": "hold", "args": {"reason": "[TEST] 확인"}}), ("done", {"done": True})):
        answers.extend([{"tool": "write_card", "args": {"kind": "needs_info", "payload": {"text": "[TEST] 중복"}}},
                        decision])
        event = Event(status, "[TEST] 확인", triggers=("medication",))
        row = supervise(DESIGN, event, PARENT, engine, factory)
        assert not answers and not row["failures"] and not row["fallbacks"]
        assert prompts[-2]["jobs"] == ["medication"] and prompts[-2]["step"] == 2
        assert any(c.get("missing_fields") for c in prompts[-2]["history"][0]["result"])
        card, = row["cards"]
        assert card["draft"]["purpose"] == "medication" and card["status"] == "pending"
        assert prompts[-1]["history"][-1]["result"] == card
        assert len(row["holds"]) == int(status == "held")
        with engine.connect() as conn:
            assert conn.execute(text("""
                SELECT d.status,n.status FROM design_b.dispatches d JOIN design_b.note_cases n USING(event_id,version,job)
                WHERE d.event_id=:event
            """), {"event": status}).one() == (status, status)
            assert conn.scalar(text("SELECT count(*) FROM design_b.cards WHERE event_id=:event"), {"event": status}) == 1
