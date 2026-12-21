"""복원한 사건 DB에서 알림장 마감·돌봄 확인을 검증해요."""

from dataclasses import replace

import pytest
from sqlalchemy import text

from app.core.pii_fields import pii_json

from agents.compare import holds
from agents.guardrails.sensitive import mask_nested
from tests.unit.test_compare_design_b_storage import engine as engine
from tests.unit.test_compare_design_b_tools import CHILD, STAFF, box


def test_empty_close_stops_direct_drafting_and_repeated_dossier_once(engine):
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM design_b.daily_records"))
        conn.execute(text("DELETE FROM design_b.care_items"))
    tools = box(engine, "note", "daily_note", CHILD)
    result = tools.call("draft_daily_notes", {"supplies": "물병"})
    stop = holds.empty_close(0, 0, 0)
    assert result["held"] and not result["count"] and not tools.trace.calls
    assert tools.call("note_dossier", {})["held"]
    assert [t["tool"] for t in tools.trace.tools] == [
        "draft_daily_notes", "note_dossier", "calendar", "photo_status", "note_dossier"]
    assert tools.trace.holds == [{"event_id": "e", "reason": stop.reason}]
    card, = tools.trace.cards
    assert (card["kind"], card["status"], card["child_id"]) == ("needs_info", "pending", CHILD.child_id)
    assert card["draft"]["text"] == stop.needs_info
    assert box(engine, "note", "daily_note", CHILD).call("note_dossier", {})["held"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT job,status FROM design_b.note_cases")).one() == ("daily_note", "held")
        assert conn.scalar(text("SELECT count(*) FROM design_b.holds")) == 1
        assert conn.scalar(text("SELECT count(*) FROM design_b.cards WHERE event_id='e'")) == 1


def test_dossier_faults_propagate_and_success_uses_one_snapshot(engine, monkeypatch):
    monkeypatch.setenv("NOTE_GATHER", "1")
    for name in ("note_dossier", "calendar", "photo_status", "photo_results"):
        failed = box(engine, "note", "daily_note", CHILD, fail=name)
        with pytest.raises(RuntimeError, match="도구 장애 주입"):
            failed.call("draft_daily_notes", {})
        assert failed.trace.tools[-1]["tool"] == name and failed.trace.tools[-1]["status"] == "error"
        assert not failed.trace.cards and not failed.trace.holds
    tools = box(engine, "note", "daily_note", replace(CHILD, activities="[TEST] 산책"), version=2)
    dossier = tools.call("note_dossier", {})
    assert not dossier["held"] and not tools.trace.cards
    assert tools.call("draft_daily_notes", {"supplies": "물병"})["count"] == 1
    assert [t["tool"] for t in tools.trace.tools] == ["note_dossier", "calendar", "photo_status", "draft_daily_notes"]
    card, = tools.trace.cards
    assert card["kind"] == "daily_note" and card["status"] == "pending" and card["child_id"] == CHILD.child_id
    assert {"[TEST] 산책", "물병"} <= {item["value"] for item in card["draft"]["content"]["items"]}
    assert not tools.trace.holds
    with engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM design_b.note_cases WHERE version=2")).one()
        assert row.status == "done" and row.note_date == CHILD.today and row.dossier["drafts"] == 1
        assert row.dossier["counts"] == dossier["counts"] and row.dossier["photos"] == dossier["photos"]


def test_care_saves_only_current_unresolved_job_with_matching_request(engine):
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT ON (type) id::text,child_id::text,requester_id::text,type
            FROM design_b.care_items WHERE classroom_id=:room AND (created_at AT TIME ZONE 'Asia/Seoul')::date=:day
              AND status='received' ORDER BY type,id
        """), {"room": STAFF.classroom_id, "day": STAFF.today}).all()
    assert {r.type for r in rows} == {"medication", "pickup"}
    for row in rows:
        scope = replace(STAFF, child_id=row.child_id, guardian_id=row.requester_id, request_id=row.id)
        consult = box(engine, scope=scope)
        requests = consult.call("care", {})
        assert any(c["request_id"] == row.id and "선생님 확인 대기" in c["content"] for c in requests)
        assert not consult.trace.cards
        tools = box(engine, "note", row.type, scope)
        tools.call("care", {"date": "2026-12-08"})
        assert not tools.trace.cards
        chunk, = tools.call("care", {})
        assert chunk["request_id"] == row.id and chunk["title"] == row.type
        card, = tools.trace.cards
        assert card["kind"] == "needs_info" and card["status"] == "pending" and not tools.trace.holds
        assert card["draft"]["purpose"] == row.type and card["draft"]["evidence_ids"] == mask_nested([row.id])
        with engine.begin() as conn:
            assert conn.scalar(text("""
                SELECT dossier->'pending_ids' FROM design_b.note_cases WHERE job=:job AND version=1
            """), {"job": row.type}) == [row.id]
            conn.execute(text("UPDATE design_b.care_items SET status='completed' WHERE id=:id"), {"id": row.id})
        closed = box(engine, "note", row.type, scope, version=2)
        assert closed.call("care", {}) and not closed.trace.cards and not closed.trace.holds
        inquiry = box(engine, scope=scope, version=2)
        requests = inquiry.call("care", {})
        label = "투약 완료" if row.type == "medication" else "인계 완료"
        chunk = next(c for c in requests if c["request_id"] == row.id)
        assert label in chunk["content"] and "completed" not in chunk["content"]
        assert chunk in inquiry.found["inquiry"][0]


def test_care_reports_only_missing_fields_of_pending_medication(engine):
    with engine.begin() as conn:
        row = conn.execute(pii_json("""
            UPDATE design_b.care_items SET body=:pii_body, care_detail=CAST(:pii_care_detail AS jsonb)
            WHERE id=(SELECT id FROM design_b.care_items WHERE classroom_id=:room AND type='medication'
                AND status='received' AND (created_at AT TIME ZONE 'Asia/Seoul')::date=:day ORDER BY id LIMIT 1)
            RETURNING id::text,child_id::text,requester_id::text
        """, writes={'pii_body': 'requests.body', 'pii_care_detail': 'requests.care_detail'}, defaults={'pii_body': '[TEST] 요청', 'pii_care_detail': {'medication_name': '약', 'medication_time': ' '}}), {"room": STAFF.classroom_id, "day": STAFF.today}).one()
    scope = replace(STAFF, child_id=row.child_id, guardian_id=row.requester_id, request_id=row.id)
    tools = box(engine, "note", "medication", scope)
    chunk, = tools.call("care", {})
    assert chunk["missing_fields"] == ["medication_dose", "medication_time"]
    assert "care_detail" not in chunk
    card, = tools.trace.cards
    message = card["draft"]["text"]
    assert "투약 용량" in message and "투약 시간" in message and "약 이름" not in message
    assert "보호자" in message and "보류" in message and "[TEST] 요청" in message
    assert not tools.trace.holds
    assert all("missing_fields" not in c for c in box(engine, scope=scope).call("care", {}))
    with engine.begin() as conn:
        conn.execute(pii_json("""
            UPDATE design_b.care_items SET care_detail=CAST(:pii_care_detail AS jsonb)
            WHERE id=:id
        """, writes={'pii_care_detail': 'requests.care_detail'}, defaults={'pii_care_detail': {'medication_name': '약', 'medication_dose': '[TEST]', 'medication_time': '아침'}}), {"id": row.id})
    complete = box(engine, "note", "medication", scope, version=2)
    filled, = complete.call("care", {})
    assert "missing_fields" not in filled and "보류" not in complete.trace.cards[0]["draft"]["text"]
    with engine.begin() as conn:
        conn.execute(text("UPDATE design_b.care_items SET status='completed',care_detail='{}' WHERE id=:id"), {"id": row.id})
    closed = box(engine, "note", "medication", scope, version=3)
    done, = closed.call("care", {})
    assert "missing_fields" not in done and not closed.trace.cards
