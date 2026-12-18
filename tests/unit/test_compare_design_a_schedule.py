"""복원한 사건 DB에 오프라인 대본의 스케줄 조회 결과를 반영해요."""

import json
from dataclasses import replace

from sqlalchemy import text

from agents.compare import holds
from agents.compare.design_a import DESIGN, events
from agents.compare.design_a.store import Dispatch
from agents.compare.design_a.tools import Toolbox
from agents.compare.worker import Trace, encode
from tests.unit import test_compare_design_a_events as installed
from tests.unit.test_compare_design_a_tools import EVENT, PARENT, STAFF
from tools.eval_compare.run import Offline

restored = installed.engine


def _run(engine, body, version=1, job="event_check", scope=STAFF):
    event = replace(EVENT, body=body, version=version, request_types=("consultation",) if scope.guardian_id else ())
    assert Dispatch(engine, event).assign(job)
    box = Toolbox(scope, engine, event, Trace("schedule", Offline), job)
    action = box.trace.model("GATHER").json("", encode(dict(
        jobs=[job], context={}, body=body, tools=box.specs(), history=[], step=1,
        untrusted_data_fields=["body", "history", "context"],
    )))
    return box, box.call(action["tool"], action["args"])


def test_date_conflict_holds_reports_evidence_and_confirmation_gets_new_version(restored):
    events.apply_action(restored, "notice_shift", STAFF, [])
    box, result = _run(restored, "과학관 일정 점검")
    stop = holds.date_conflict(result)
    assert stop and not box.trace.cards
    assert box.trace.holds == [dict(event_id=EVENT.id, reason=stop.reason, evidence=list(stop.evidence))]
    report, = box.trace.reports
    assert report["needed"] == "correction" and report["from"] == "schedule"
    assert all(f"{f['id']} {f['date']}" in report["reason"] for f in result["facts"])
    assert box.dispatch.assign("correction", report)
    reply = Toolbox(STAFF, restored, box.event, Trace("reply", Offline), "correction")
    assert reply.call("schedule_read", {}) == dict(result, held=True)
    with restored.connect() as conn:
        assert conn.execute(text("SELECT reason,evidence FROM design_a.holds")).one() == (stop.reason, list(stop.evidence))
        assert conn.execute(text("""
            SELECT status,report FROM design_a.dispatch WHERE job='event_check'
        """)).one() == ("held", [report])

    events.apply_action(restored, "director_confirm", STAFF, [])
    checked, clean = _run(restored, "과학관 일정 점검", version=2)
    assert clean["facts"] and not clean["conflicts"] and not checked.trace.holds and not checked.trace.reports
    card, = checked.trace.cards
    assert (card["kind"], card["status"], card["version"]) == ("director_report", "pending", 2)
    assert "2026-12-10(목)" in card["draft"]["text"]
    assert card["draft"]["evidence_ids"] == [f["id"] for f in clean["facts"]]
    assert not checked.dispatch.remaining("schedule")
    assert reply.call("schedule_read", {}) == dict(result, held=True)
    with restored.connect() as conn:
        assert conn.execute(text("""
            SELECT facts,conflicts,held FROM design_a.event_checks WHERE version=2
        """)).one() == (clean["facts"], [], False)


def test_weekday_conflict_and_existing_correction_still_hold(restored):
    events.apply_action(restored, "weekday_error", STAFF, [])
    weekday, result = _run(restored, "크리스마스 일정 점검")
    assert any(c["kind"] == "weekday" for c in result["conflicts"])
    assert weekday.trace.holds and weekday.trace.reports[0]["needed"] == "correction"
    events.apply_action(restored, "pending_correction", STAFF, [])
    pending, result = _run(restored, "재롱잔치 일정 점검", version=2)
    assert result["conflicts"] and pending.trace.holds and not pending.dispatch.remaining("schedule")
    assert not pending.trace.reports and not pending.trace.cards
    with restored.connect() as conn:
        assert conn.execute(text("SELECT version,held FROM design_a.event_checks ORDER BY version")).all() == [
            (1, True), (2, True)]
        assert conn.scalar(text("SELECT count(*) FROM design_a.holds")) == 2


def test_empty_consultation_needs_info_only_and_available_slots_stay_open(restored):
    box, slots = _run(restored, "2026-12-10 상담 신청", job="consultation", scope=PARENT)
    assert slots and not box.trace.cards and box.dispatch.remaining("schedule") == ["consultation"]
    card = box.call("write_card", {"kind": "consult_slots", "payload": {}})
    assert box.trace.cards == [card] and card["draft"]["slots"] == slots
    history = json.loads(json.dumps([{"cards": box.trace.cards}], default=str))
    selected = events.apply_action(restored, "teacher_confirm", PARENT, history)["selected"]
    assert selected == history[0]["cards"][0]["draft"]["slots"][0]
    with restored.begin() as conn:
        conn.execute(text("UPDATE design_a.rooms SET is_active=false"))
    full, slots = _run(restored, "2026-12-10 상담 신청", version=2, job="consultation", scope=PARENT)
    assert slots == [] and not full.trace.holds and not full.trace.reports
    card, = full.trace.cards
    assert (card["kind"], card["status"], card["child_id"]) == ("needs_info", "pending", PARENT.child_id)
    assert "다른 가능한 날짜" in card["draft"]["text"] and not full.dispatch.remaining("schedule")
    with restored.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM design_a.holds")) == 0
        assert conn.execute(text("SELECT kind,status FROM design_a.cards WHERE event_id=:id AND version=2"),
                            dict(id=EVENT.id)).one() == ("needs_info", "pending")


def test_event_keyword_and_only_matching_forecast_reach_report(restored):
    assert Dispatch(restored, EVENT).assign("event_check")
    box = Toolbox(STAFF, restored, EVENT, Trace("schedule", Offline), "event_check")
    descriptions = {spec["name"]: spec["description"] for spec in box.specs()}
    assert "한 낱말" in DESIGN.roles["schedule"].prompt
    assert all("한 낱말" in descriptions[name] for name in ("calendar", "event_check"))
    assert not box.call("event_check", {"query": "별빛반 과학관 견학"})["facts"]
    assert not box.trace.cards and not box.trace.holds
    rows = box.call("calendar", {"query": "과학관"})
    assert {"notice", "schedule"} <= {row["source"] for row in rows}
    other, = box.call("forecast", {"date": "2026-12-09"})
    weather, = box.call("forecast", {"date": "2026-12-10"})
    check = box.call("event_check", {"query": "과학관"})
    card, = box.trace.cards
    assert card["kind"] == "director_report" and not box.trace.holds
    assert weather["content"] in card["draft"]["text"] and other["content"] not in card["draft"]["text"]
    ids = card["draft"]["evidence_ids"]
    assert weather["chunk_id"] in ids and other["chunk_id"] not in ids
    assert ids == [f["id"] for f in check["facts"]]
