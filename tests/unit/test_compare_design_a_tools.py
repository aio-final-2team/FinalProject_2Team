"""설계 A의 도구를 복원 DB와 로컬 모델 대역으로 검증해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from agents.compare.design_a import DESIGN, events
from agents.compare.design_a.ports import Event, NotePhotos, Scope
from agents.compare.design_a.store import Dispatch
from agents.compare.design_a.tools import TOOLS, Toolbox
from agents.compare.worker import Trace
from app.mock import seed
from app.modules.documents import embedding
from tests.unit import test_compare_design_a_events as installed
from tools.eval_compare import env
from tools.eval_compare.run import Offline

restored = installed.engine
STAFF = Scope(str(seed.ORG), str(seed.CLASS_STAR), str(seed.TEACHER), env.START, env)
PARENT = replace(STAFF, child_id=str(seed.CHILD), guardian_id=str(seed.PARENT))
EVENT = Event("ev", "안내")


@pytest.fixture
def box(restored, monkeypatch):
    monkeypatch.setattr(embedding, "enabled", lambda: False)

    def make(job, scope=STAFF, event=EVENT, fail=None, factory=Offline):
        Dispatch(restored, event).assign(job)
        return Toolbox(scope, restored, event, Trace(DESIGN.routes[job], factory), job, fail)

    return make


def test_tool_permissions_input_guards_and_fault_injection(box):
    assert len(TOOLS) == 22
    for spec, schema in TOOLS.values():
        defaults = {k: v["default"] for k, v in spec["args"]["properties"].items() if "default" in v}
        if defaults:
            assert schema.model_validate(defaults) == schema.model_validate({})
    for value in ("", "   "):
        with pytest.raises(ValueError):
            TOOLS["event_check"][1].model_validate({"query": value})
        with pytest.raises(ValueError):
            TOOLS["consult_slots"][1].model_validate({"date": value})
    for actor, role in DESIGN.roles.items():
        tool = box(next(j for j, owner in DESIGN.routes.items() if owner == actor))
        specs = tool.specs()
        assert {s["name"] for s in specs} == set(role.tools)
        assert all(s["args"]["additionalProperties"] is False and s["description"] for s in specs)
    for job, name, args, fail in [
        ("consultation", "consult_slots", {"date": "2026-12-10"}, "consult_slots"),
        ("inquiry", "draft_answer", {}, "draft_answer"),
        ("event_check", "event_check", {"query": "행사"}, "calendar"),
        ("daily_note", "photo_status", {}, "photo_results"),
    ]:
        with pytest.raises(RuntimeError, match="도구 장애 주입"):
            box(job, fail=fail).call(name, args)
    reply = box("inquiry")
    with pytest.raises(PermissionError):
        reply.call("event_check", {"query": "행사"})
    with pytest.raises(ValueError):
        reply.call("documents", dict(doc_type="notice", query="행사", classroom_id="다른 반"))
    for key in ("child_id", "request_id", "status", "version"):
        with pytest.raises(ValueError):
            reply.call("write_card", dict(kind="reply_draft", payload={"nested": [{key: "다른 값"}]}))
    with pytest.raises(PermissionError):
        box("inquiry", replace(PARENT, guardian_id=str(seed.PARENT_OTHER)))
    with pytest.raises(PermissionError):
        box("photo", replace(STAFF, teacher_id=str(seed.TEACHER_OTHER)))


def test_complaint_isolated_from_other_job_and_child_evidence(box):
    event = replace(EVENT, request_types=("complaint", "inquiry"))
    complaint = box("complaint", PARENT, event)
    for name in ("child_records", "daily_notes", "care", "schedule_read"):
        with pytest.raises(PermissionError):
            complaint.call(name, {})
    for kind in ("schedule", "menu"):
        with pytest.raises(PermissionError):
            complaint.call("documents", dict(doc_type=kind, query="행사"))
    assert "child_notes" not in complaint.call("memories", {})
    assert all(c["source"] == "notice" for c in complaint.call("calendar", {"query": "행사"}))
    assert not complaint.found
    reply = box("inquiry", PARENT, event)
    assert reply.call("child_records", {})
    assert reply.call("daily_notes", {"date": "2026-12-08"})
    with pytest.raises(ValueError):
        reply.call("care", {"date": "2026-11-01"})
    assert reply.call("group_inquiries", {})


def test_concurrent_card_hold_report_and_dispatch(box, restored):
    first, second = box("event_check"), box("event_check")
    bus = first.dispatch
    assert not bus.assign("event_check") and bus.remaining("schedule") == ["event_check"]
    payload = dict(kind="director_report", payload={"text": "010-1111-2222"})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda b: b.call("write_card", payload), (first, second)))
    assert sum(bool(r.get("already_exists")) for r in results) == 1
    assert len(first.trace.cards + second.trace.cards) == 1
    assert not bus.remaining("schedule")
    first.call("hold", {"reason": "확인"})
    first.call("report_to_supervisor", {"reason": "정정 요청", "needed": "correction"})
    assert bus.assign("correction", first.trace.reports[0])
    assert bus.remaining("reply") == ["correction"]
    card = first.call("open_cards", {})
    assert any(c["draft"] == {"text": "[전화번호]"} and c["status"] == "pending" for c in card)
    assert not any(c["draft"] == {"text": "[전화번호]"} for c in box("inquiry", PARENT).call("open_cards", {}))
    with restored.connect() as conn:
        assert conn.execute(text("SELECT job,actor,reason FROM design_a.holds")).one() == ("event_check", "schedule", "확인")
        assert conn.execute(text("""
            SELECT job,status,report FROM design_a.dispatch WHERE actor='schedule' OR job='correction' ORDER BY job
        """)).all() == [("correction", "open", first.trace.reports), ("event_check", "held", first.trace.reports)]
        assert conn.scalar(text("SELECT count(*) FROM design_a.cards WHERE event_id='ev'")) == 1


def test_document_calendar_and_schedule_read_scoped_to_event_version(box, restored, monkeypatch):
    schedule = box("event_check")
    events.apply_action(restored, "notice_shift", STAFF, [])
    check = schedule.call("event_check", {"query": "과학관"})
    assert check["conflicts"] and check["facts"]
    assert not schedule.call("calendar", {"query": "과학관·없는단어"})
    reply = box("correction")
    assert reply.call("schedule_read", {}) == dict(check, held=True)
    for scope, event in [(PARENT, EVENT), (STAFF, replace(EVENT, version=2)), (STAFF, replace(EVENT, id="next"))]:
        assert not box("correction", scope, event).call("schedule_read", {})["facts"]
    monkeypatch.setattr(embedding, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "embed", lambda _: [[1.0] * 1024])
    inquiry = box("inquiry", PARENT, replace(EVENT, request_types=("inquiry",)))
    docs = inquiry.call("documents", dict(doc_type="notice", query="과학관 견학"))
    assert docs and all("과학관" in c["content"] and "견학" in c["content"] for c in docs)
    assert any("12/11" in c["content"] or "12-11" in c["content"] for c in docs)
    assert "prior_answer" in inquiry.call("memories", {})
    assert inquiry.call("forecast", {"date": "2026-12-10"})[0]["chunk_id"] < 0
    assert inquiry.call("law_article", {"key": "infection"})[0]["chunk_id"] == -1
    card = inquiry.call("draft_answer", {})
    assert card["kind"] == "reply_draft" and card["status"] == "pending" and inquiry.trace.calls


def test_consult_slots_require_current_candidates_and_summary_uses_injected_model(box, restored):
    schedule = box("consultation", PARENT, replace(EVENT, request_types=("consultation",)))
    assert isinstance(schedule.call("consult_history", {}), list)
    assert schedule.call("consult_slots", {"date": "2026-12-12"}) == []
    with pytest.raises(ValueError):
        schedule.call("write_card", dict(kind="consult_slots", payload={}))
    slots = schedule.call("consult_slots", {"date": "2026-12-10"})
    assert 0 < len(slots) <= 3 and all(s["start"] > STAFF.now for s in slots)
    with pytest.raises(ValueError):
        schedule.call("write_card", dict(kind="consult_slots", payload={"slots": slots}))
    card = schedule.call("write_card", dict(kind="consult_slots", payload={}))
    assert card["draft"]["slots"] == slots and card["status"] == "pending"
    with restored.begin() as conn:
        conn.execute(text("UPDATE design_a.rooms SET is_active=false"))
    assert not schedule.call("consult_slots", {"date": "2026-12-10"})

    def factory(role, calls):
        assert role == "DOCUMENT"
        return SimpleNamespace(json=lambda system, user: {"summary": "상담 요약"})

    scope = replace(STAFF, child_id=PARENT.child_id, transcript="면담 대본")
    summary = box("consult_summary", scope, factory=factory).call("summarize_consultation", {})
    assert summary["kind"] == "consult_summary" and summary["draft"] == {"summary": "상담 요약"}


def test_photo_visibility_and_note_photo_metadata(box, restored):
    scope = replace(STAFF, now=env.START - timedelta(days=1))
    photo = box("photo", scope)
    rows = photo.call("photo_results", {})
    assert len(rows) == box("daily_note", scope).call("photo_status", {})["photo_count"] == 6
    pid, cid = next((str(p["id"]), str(f["child_id"])) for p in rows for f in p["faces"]
                    if f["child_id"] and f["decision"] == "auto")
    activity = dict(title="활동", text="기록", photo_ids=[pid], sources=[], confirmed=True)
    note = box("daily_note", replace(scope, child_id=cid, activity_items=(activity,)))
    photos = NotePhotos(note, note.note_payload("")["children"][0])
    assert photos.call("child_photos", {})[0]["photo_id"] == pid
    with pytest.raises(ValueError):
        photos.call("child_photos", {"date": "2026-12-07"})
    with pytest.raises(PermissionError):
        box("photo", PARENT).call("photo_results", {})
    with restored.connect() as conn:
        room, teacher, target = conn.execute(text("""
            SELECT c.classroom_id,s.user_id,c.id FROM public.child_guardians g
            JOIN public.children c ON c.id=g.child_id
            JOIN public.classroom_staff s ON s.classroom_id=c.classroom_id
            JOIN public.users u ON s.user_id=u.id AND u.role='teacher' AND u.is_active
            WHERE g.user_id=:parent AND (s.valid_from IS NULL OR s.valid_from<=:day)
              AND (s.valid_to IS NULL OR s.valid_to>=:day) ORDER BY s.user_id LIMIT 1
        """), dict(parent=seed.demo_id("4503"), day=scope.today)).one()
    other = replace(scope, classroom_id=str(room), teacher_id=str(teacher), child_id=str(target))
    affected = box("photo", other, replace(EVENT, id="withdrawal"))
    assert not any(p["consent_missing"] for p in affected.call("photo_results", {}))
    events.apply_action(restored, "face_withdrawn", other, [])
    after = affected.call("photo_results", {})
    assert any(p["consent_missing"] and not p["publishable"] for p in after)
    assert not any(f["child_id"] or f["candidates"] for p in after for f in p["faces"])
    assert photo.call("photo_results", {}) == rows


def test_daily_note_care_history_and_child_scope(box, restored, monkeypatch):
    monkeypatch.setenv("NOTE_GATHER", "on")
    with restored.connect() as conn:
        child, guardian, created = conn.execute(text("""
            SELECT child_id,requester_id,created_at FROM design_a.care_requests
            WHERE classroom_id=:room AND status='completed' ORDER BY created_at DESC LIMIT 1
        """), dict(room=seed.CLASS_STAR)).one()
    scope = replace(PARENT, child_id=str(child), guardian_id=str(guardian), now=created)
    care = box("pickup", scope)
    assert care.call("care", {})
    note = box("daily_note", replace(scope, guardian_id=None, activities="활동 기록"))
    payload = note.note_payload("준비물")
    assert len(payload["children"]) == 1
    assert any(r["care"]["completed_at"] for r in payload["children"][0]["requests"])
    assert note.call("draft_daily_notes", {"supplies": "준비물"})["count"] == 1
    assert note.trace.cards[0]["kind"] == "daily_note" and note.trace.cards[0]["child_id"] == str(child)
    duplicate = note.call("draft_daily_notes", {"supplies": "다른 준비물"})
    assert duplicate["already_exists"] and duplicate["count"] == 0 and len(note.trace.cards) == 1
    assert "draft_failed" not in note.trace.fallbacks
