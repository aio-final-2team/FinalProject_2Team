"""복원한 사건 DB와 오프라인 모델로 알림장 마감과 돌봄 확인을 검증해요."""

from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core.pii_fields import pii_text
from agents.compare import holds
from agents.compare.design_a.supervisor import supervise
from tests.unit import test_compare_design_a_flow as flow
from tests.unit import test_compare_design_a_tools as tools

restored, box = tools.restored, tools.box


def test_write_card_guides_to_note_close_and_only_offers_queried_slots(box):
    def kinds(tool):
        spec = next(s for s in tool.specs() if s["name"] == "write_card")
        return spec["args"]["properties"]["kind"]["enum"]

    note = box("daily_note", replace(tools.STAFF, child_id=tools.PARENT.child_id))
    reply = box("inquiry", tools.PARENT)
    schedule = box("consultation", tools.PARENT)
    payload = {"text": "[TEST] 직접 쓴 문안", "evidence_ids": [], "purpose": "검토"}
    for tool in (note, reply, schedule):
        assert not {"daily_note", "consult_slots"}.intersection(kinds(tool))
    result = note.call("write_card", dict(kind="daily_note", payload=payload))
    assert not result["saved"] and "draft_daily_notes" in result["message"]
    result = reply.call("write_card", dict(kind="consult_slots", payload=payload))
    assert not result["saved"] and "report_to_supervisor" in result["message"]
    assert not reply.call("write_card", dict(kind="daily_note", payload=payload))["saved"]
    with pytest.raises(ValueError):
        note.call("write_card", dict(kind="daily_note", payload={"child_id": tools.PARENT.child_id}))
    assert not note.trace.cards and not reply.trace.cards
    assert note.dispatch.remaining("note") and reply.dispatch.remaining("reply")
    assert note.call("draft_daily_notes", {})["count"] == 1
    assert note.call("write_card", dict(kind="daily_note", payload=payload))["already_exists"]
    assert len(note.trace.cards) == 1 and not note.trace.holds
    assert schedule.call("consult_slots", {"date": "2026-12-10"})
    assert "consult_slots" in kinds(schedule) and "consult_slots" not in kinds(reply)
    assert not schedule.call("consult_slots", {"date": "2026-12-12"})
    assert "consult_slots" not in kinds(schedule)


def test_empty_close_holds_once_without_drafting(box, restored):
    scope = replace(tools.STAFF, child_id=tools.PARENT.child_id, now=tools.STAFF.now + timedelta(days=1))
    note = box("daily_note", scope, fail="calendar")
    with pytest.raises(RuntimeError, match="도구 장애 주입"):
        note.call("calendar", {"query": "행사"})
    result = note.call("draft_daily_notes", {"supplies": "준비물만 있음"})
    assert result == {"held": True, "count": 0, "needs_check": 1}
    assert note.call("draft_daily_notes", {})["already_exists"]
    assert note.call("draft_daily_notes", {"supplies": ""})["already_exists"]
    stop = holds.empty_close([], [], [])
    assert not note.trace.calls and not note.trace.reports
    assert note.trace.holds == [{"event_id": note.event.id, "reason": stop.reason}]
    card, = note.trace.cards
    assert (card["kind"], card["status"], card["child_id"]) == ("needs_info", "pending", scope.child_id)
    assert card["draft"]["text"] == stop.needs_info
    with restored.connect() as conn:
        assert conn.execute(text("""
            SELECT n.note_date,n.empty_inputs,n.calendar_checked,d.status
            FROM design_a.note_runs n JOIN design_a.dispatch d USING (event_id,version)
        """)).one() == (scope.today, True, False, "held")


def test_close_tracks_calendar_by_version_and_reads_design_records(box, restored, monkeypatch):
    monkeypatch.setenv("NOTE_GATHER", "on")
    scope = replace(tools.STAFF, child_id=tools.PARENT.child_id)
    with restored.begin() as conn:
        conn.execute(pii_text("""
            UPDATE design_a.daily_records SET body=:body
            WHERE child_id=:child AND note_date=:day AND deleted_at IS NULL
        """, writes={"body": "daily_records.body"}),
                     dict(body="[TEST] 탑을 쌓았어요.", child=scope.child_id, day=scope.today))
    first = box("daily_note", scope)
    rows = first.call("calendar", {"query": "과학관"})
    assert rows
    assert first.call("draft_daily_notes", {"supplies": "물병"})["count"] == 1
    card, = first.trace.cards
    assert card["kind"] == "daily_note" and card["child_id"] == scope.child_id
    items = {i["key"]: i["value"] for i in card["draft"]["content"]["items"]}
    assert items["supplies"] == "물병" and "탑을 쌓았어요" in items["child"]
    assert not first.trace.holds
    second = box("daily_note", scope, replace(tools.EVENT, version=2))
    assert second.call("draft_daily_notes", {})["count"] == 1
    with restored.connect() as conn:
        assert conn.execute(text("""
            SELECT version,calendar_checked,empty_inputs FROM design_a.note_runs ORDER BY version
        """)).all() == [(1, True, False), (2, False, False)]
    with pytest.raises(PermissionError):
        box("daily_note", tools.PARENT).call("draft_daily_notes", {})


def test_care_review_is_scoped_to_current_unfinished_request(box, restored):
    for job in ("medication", "pickup"):
        for status in ("received", "assigned", "completed"):
            with restored.connect() as conn:
                row = conn.execute(text("""
                    SELECT r.id,r.child_id,r.requester_id,r.classroom_id,r.created_at,s.user_id
                    FROM design_a.care_requests r JOIN public.classroom_staff s
                      ON (r.org_id,r.classroom_id)=(s.org_id,s.classroom_id)
                    JOIN public.users u ON u.id=s.user_id AND u.role='teacher' AND u.is_active
                    WHERE r.type=:job AND r.status=:status ORDER BY r.id,s.user_id LIMIT 1
                """), dict(job=job, status=status)).one()
            scope = replace(tools.PARENT, classroom_id=str(row.classroom_id), teacher_id=str(row.user_id),
                            child_id=str(row.child_id), guardian_id=str(row.requester_id),
                            request_id=str(row.id), now=row.created_at)
            event = replace(tools.EVENT, id=f"{job}-{status}", request_types=(job,))
            care = box(job, scope, event)
            assert care.call("care", {})
            assert not care.trace.holds
            if status == "completed":
                assert not care.trace.cards
                continue
            care.call("care", {})
            card, = care.trace.cards
            assert card["kind"] == "needs_info" and card["status"] == "pending"
            assert card["draft"]["evidence"] == [{"request_id": str(row.id)}]
            assert "확인 대기" in card["draft"]["text"]
            if status == "received":
                unbound = box(job, replace(scope, request_id=None), replace(event, id=f"{job}-unbound"))
                assert unbound.call("care", {})
                assert {"request_id": str(row.id)} in unbound.trace.cards[0]["draft"]["evidence"]

                def reply(data):
                    if "request_type" in data:
                        return {"risk_level": "normal"}
                    if data["history"]:
                        return flow.call("write_card", kind="needs_info", payload={"text": "[TEST] 중복"})
                    return flow.call("care")

                step = supervise(replace(event, id=f"{job}-flow"), scope, restored, flow.model(reply))
                assert len(step["cards"]) == 1 and [t["tool"] for t in step["tools"]] == ["care"]
                assert not step["failures"]
            inquiry = box("inquiry", scope, event)
            assert inquiry.call("care", {}) and not inquiry.trace.cards
