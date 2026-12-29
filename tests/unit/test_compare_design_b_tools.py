"""B 역할 도구를 가짜 모델과 사건별 PG 복제본으로 확인해요."""

from dataclasses import replace
from typing import get_args

import pytest
from sqlalchemy import text

from agents.compare.design_b import ledger, storage
from agents.compare.design_b.dossier import ChildPhotos
from agents.compare.design_b.tools import ROLE_TOOLS, TOOLS, Event, Scope, Toolbox
from agents.compare.worker import Trace
from app.api.schemas.actions import CardKind
from app.mock import seed
from app.modules.documents import embedding
from app.modules.documents.tools import MAX_QUERY
from tests.unit.test_compare_design_b_storage import engine as engine
from tools.eval_compare import env, run

STAFF = Scope(str(seed.ORG), str(seed.CLASS_STAR), str(seed.TEACHER), env.START, env)
CHILD = replace(STAFF, child_id=str(seed.CHILD))
PARENT = replace(CHILD, guardian_id=str(seed.PARENT))


def box(engine, actor="consult", job="inquiry", scope=STAFF, *, fail=None, version=1):
    event = Event("e", "[TEST] 문의", (job,) if scope.guardian_id else (), (job,), version)
    return Toolbox(scope, engine, event, Trace(actor, run.Offline), fail, job=job)


def test_role_scope_complaint_and_item_evidence(engine, monkeypatch):
    monkeypatch.setattr(embedding, "enabled", lambda: False)
    assert set(TOOLS) == set().union(*ROLE_TOOLS.values()) and len(TOOLS) == 23
    for actor, names in ROLE_TOOLS.items():
        tools = box(engine, actor)
        assert {s["name"] for s in tools.specs()} == set(names)
        assert all(s["args"]["additionalProperties"] is False for s in tools.specs())
        with pytest.raises(PermissionError):
            tools.call(next(iter(set(TOOLS) - set(names))), {})
    tools = box(engine, scope=PARENT)
    for spec, schema, _ in TOOLS.values():
        defaults = {k: v["default"] for k, v in spec["args"]["properties"].items() if "default" in v}
        if defaults:
            assert schema.model_validate(defaults) == schema.model_validate({})
    kinds = TOOLS["write_card"][0]["args"]["properties"]["kind"]["enum"]
    assert set(kinds) == set(get_args(CardKind)) - {"daily_note"}
    with pytest.raises(ValueError):
        tools.call("write_card", {"kind": "daily_note", "payload": {"text": "[TEST]"}})
    with pytest.raises(ValueError):
        tools.call("event_check", {"query": ""})
    with pytest.raises(ValueError):
        tools.call("child_records", {"child_id": "다른 아이"})
    with pytest.raises(ValueError):
        tools.call("write_card", {"kind": "needs_info", "payload": {"items": [{"status": "sent"}]}})
    with pytest.raises(PermissionError):
        box(engine, scope=replace(PARENT, guardian_id=STAFF.teacher_id)).call("child_records", {})
    assert tools.call("daily_notes", {"date": "2026-12-08"})
    for name in ("care", "child_records", "group_inquiries"):
        assert isinstance(tools.call(name, {}), list)
    assert "child_notes" not in tools.call("memories", {})
    tools.job = "complaint"
    for name in ("care", "child_records", "daily_notes", "consult_history", "event_check"):
        with pytest.raises(PermissionError):
            tools.call(name, {"query": "행사"} if name == "event_check" else {})
    for kind in ("menu", "schedule"):
        with pytest.raises(PermissionError):
            tools.call("documents", dict(doc_type=kind, query="행사"))
    assert "child_notes" not in tools.call("memories", {})
    assert tools.call("draft_answer", {})["draft"]["no_evidence"]
    assert not tools.found["complaint"] and tools.found["inquiry"]


def test_dispatch_holds_card_uniqueness_and_case_link(engine):
    tools = box(engine, job="event_check")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO design_b.cases(event_id,version,classroom_id) VALUES ('e',1,:class)"), tools.params)
        conn.execute(text("INSERT INTO design_b.case_items(event_id,version,job) VALUES ('e',1,'event_check')"))
    assert tools.call("case_status", {})["pending"] == ["event_check"]
    tools.call("report_to_supervisor", {"needed": "photo", "reason": "사진 검토"})
    assert ledger.dispatch(engine, tools.event, "photo", "photo", "consult", "사진 검토")
    assert not ledger.dispatch(engine, tools.event, "photo", "photo")
    tools.call("hold", {"reason": "확인 010-1234-5678"})
    assert tools.trace.holds == [{"event_id": "e", "reason": "확인 [전화번호]"}]
    args = dict(kind="reply_draft", payload={"text": "회신 010-1234-5678", "evidence_ids": [30]})
    card = tools.call("write_card", args)
    assert card == dict(event_id="e", version=1, kind="reply_draft", status="pending", request_id=None,
                        classroom_id=STAFF.classroom_id, child_id=None, draft={"text": "회신 [전화번호]", "evidence_ids": [30]})
    assert tools.call("write_card", dict(kind="reply_draft", payload={"text": "다른 초안"})) == card
    assert tools.trace.cards == [card]
    state = tools.call("case_status", {})
    assert state["items"][0]["evidence_ids"] == [30]
    assert not state["pending"] and state["items"][0]["card_id"] and state["items"][0]["status"] == "done"
    tools.call("write_card", dict(kind="reply_draft", payload={"purpose": "correction", "text": "정정"}))
    box(engine, version=2).call("write_card", args)
    box(engine, scope=PARENT).call("write_card", args)
    replies = [c for c in box(engine, scope=PARENT).call("open_cards", {}) if c["draft"] == card["draft"]]
    assert len(replies) == 1 and replies[0]["version"] == 1
    with engine.connect() as conn:
        assert conn.scalars(text("SELECT status FROM design_b.dispatches ORDER BY id")).all() == ["reported", "pending"]
        assert conn.scalar(text("SELECT reason FROM design_b.holds")) == "확인 [전화번호]"
        assert conn.scalar(text("SELECT count(*) FROM design_b.cards WHERE event_id='e' AND status='pending'")) == 4


def test_calendar_pending_correction_and_trace(engine):
    tools = box(engine, job="event_check")
    storage.apply_action(engine, "pending_correction", STAFF, [])
    result = tools.call("event_check", {"query": "재롱잔치"})
    assert result["conflicts"] and tools.trace.tools[-1]["conflicts"] == result["conflicts"]
    assert any(c["draft"].get("purpose") == "correction" for c in tools.call("open_cards", {}))
    assert tools.call("calendar", {"query": "과학관·견학"})
    assert tools.call("forecast", {"date": "2026-12-10"})[0]["chunk_id"] < 0
    assert tools.call("law_article", {"key": "infection"})[0]["chunk_id"] == -1
    with pytest.raises(ValueError):
        tools.call("forecast", {"date": "2026-12-13"})


def test_vector_search_writer_and_verified_document_links(engine, monkeypatch):
    tools = box(engine, scope=PARENT)
    monkeypatch.setattr(embedding, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "embed", lambda _: [[1.0] + [0.0] * 1023])
    assert "prior_answer" in tools.call("memories", {})
    spec, schema, _ = TOOLS["documents"]
    assert spec["args"]["properties"]["query"]["maxLength"] == MAX_QUERY
    assert schema(doc_type="notice", query="가" * MAX_QUERY).query == "가" * MAX_QUERY
    for query in (" ", "가" * (MAX_QUERY + 1)):
        with pytest.raises(ValueError):
            tools.call("documents", {"doc_type": "notice", "query": query})
    chunks = tools.call("documents", {"doc_type": "notice", "query": "과학관 견학"})
    assert chunks and all("과학관" in c["content"] and "견학" in c["content"] for c in chunks)
    card = tools.call("draft_answer", {})
    assert card["draft"]["evidence"] and not card["draft"]["no_evidence"]
    assert {r["role"] for r in tools.trace.calls} == {"DOCUMENT", "CHECKER"}
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT e.chunk_id,e.quote FROM design_b.card_evidence e JOIN design_b.cards c ON c.id=e.card_id
            WHERE c.event_id='e' ORDER BY e.rank
        """)).all()
    assert rows == [(e["chunk_id"], e["quote"]) for e in card["draft"]["evidence"]]


def test_available_slots_exclude_busy_and_summary_uses_measured_model(engine):
    tools = box(engine, job="consultation", scope=PARENT)
    assert isinstance(tools.call("consult_history", {}), list)
    args = {"date": "2026-12-10"}
    candidates = tools.call("consult_slots", args)
    assert 0 < len(candidates) <= 3 and all(c["start"] > STAFF.now for c in candidates)
    first = candidates[0]
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO design_b.staff_busy(id,org_id,user_id,period,kind,created_at)
            VALUES (-1,:org,:teacher,tstzrange(:start,:end,'[)'),'meeting',:now)
        """), tools.params | first)
    available = tools.call("consult_slots", args)
    assert available and first["start"] not in {s["start"] for s in available}
    write = {"kind": "consult_slots", "payload": {}}
    assert tools.call("write_card", write)["draft"]["slots"][0]["start"] == str(available[0]["start"])
    assert tools.call("consult_slots", {"date": "2026-12-12"}) == []
    with pytest.raises(ValueError):
        tools.call("write_card", write)
    with pytest.raises(PermissionError):
        tools.call("summarize_consultation", {})
    summary = box(engine, job="consult_summary", scope=replace(CHILD, transcript=env.transcripts()["consult-01"]))
    assert summary.call("summarize_consultation", {})["kind"] == "consult_summary"
    assert [r["role"] for r in summary.trace.calls] == ["DOCUMENT"]


def test_photo_review_scope_consent_and_child_photo_input(engine):
    with engine.connect() as conn:
        day, photo, child, room, teacher = conn.execute(text("""
            SELECT p.taken_on,p.id::text,f.child_id::text,p.classroom_id::text,s.user_id::text
            FROM design_b.photo_review_queue p JOIN design_b.photo_faces f ON p.id=f.photo_id
            JOIN design_b.child_consents a ON a.child_id=f.child_id
            JOIN public.child_guardians g ON g.child_id=f.child_id
            JOIN public.classroom_staff s ON s.classroom_id=p.classroom_id
            JOIN public.users u ON u.id=s.user_id AND u.is_active AND u.role='teacher'
            WHERE g.user_id=:parent AND f.decision='auto' AND a.ai AND a.face
              AND (s.valid_from IS NULL OR s.valid_from<=p.taken_on) AND (s.valid_to IS NULL OR s.valid_to>=p.taken_on)
            ORDER BY p.id,s.user_id LIMIT 1
        """), {"parent": seed.demo_id("4503")}).one()
    scope = replace(STAFF, now=STAFF.now.replace(day=day.day, month=day.month), photo_ids=(photo,),
                    classroom_id=room, teacher_id=teacher,
                    activity_items=({"photo_ids": [photo], "title": "활동", "text": "산책"},))
    tools = box(engine, "photo", "photo", scope)
    results = tools.call("photo_results", {})
    assert [str(p["id"]) for p in results] == [photo]
    assert tools.call("photo_status", {})["photo_count"] == 1
    photos = ChildPhotos(tools, {"child_id": child})
    assert photos.call("child_photos", {})[0]["photo_id"] == photo
    scoped = box(engine, "photo", "photo", replace(scope, child_id=child))
    assert scoped.call("photo_results", {})[0]["faces"]
    storage.apply_action(engine, "face_withdrawn", scope, [])
    withdrawn = scoped.call("photo_results", {})[0]
    assert withdrawn["consent_missing"] and not withdrawn["publishable"] and not photos.call("child_photos", {})
    assert all(f["child_id"] is None and not f["candidates"] for f in withdrawn["faces"])
    with pytest.raises(ValueError):
        photos.call("child_photos", {"date": "1900-01-01"})
    with pytest.raises(PermissionError):
        box(engine, "photo", "photo", PARENT).call("photo_results", {})


def test_dossier_collects_once_and_daily_notes_keep_child_scope(engine, monkeypatch):
    monkeypatch.setenv("NOTE_GATHER", "1")
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO design_b.menu_book
            (id,org_id,document_id,day,meal,dishes,legend,evidence,status)
            VALUES (gen_random_uuid(),:org,:doc,:day,'점심',
                '[{"name":"밥","marks":"","numbers":[]}]','{}','{}','pending')"""),
                     dict(org=seed.ORG, doc=seed.MENU, day=STAFF.today))
    tools = box(engine, "note", "daily_note", replace(STAFF, activities="산책했어요."))
    dossier = tools.call("note_dossier", {})
    assert dossier["counts"]["activities"] == 1 and dossier["counts"]["care"] > 0
    assert dossier["menu"] and dossier["calendar"] and "photo_count" in dossier["photos"]
    assert [r["tool"] for r in tools.trace.tools] == ["note_dossier", "calendar", "photo_status"]
    assert all(r["status"] == "ok" and r["seconds"] >= 0 for r in tools.trace.tools)
    assert tools.call("draft_daily_notes", {})["count"] == len(dossier["children"])
    assert len(tools.trace.tools) == 4
    assert {c["child_id"] for c in tools.trace.cards} == {c["child_id"] for c in dossier["children"]}
    assert all(c["kind"] == "daily_note" and c["status"] == "pending" for c in tools.trace.cards)
    assert "draft_failed" not in tools.trace.fallbacks
    assert {r["role"] for r in tools.trace.calls} >= {"GATHER", "DOCUMENT"}
    assert len(box(engine, "note", "daily_note", CHILD).call("note_dossier", {})["children"]) == 1


def test_fault_injection_direct_aliases_and_dossier_subcalls(engine):
    for name, fail, args in (("consult_slots", "consult_slots", {"date": "2026-12-10"}),
                             ("draft_answer", "draft_answer", {}), ("event_check", "calendar", {"query": "행사"}),
                             ("photo_status", "photo_results", {}), ("note_dossier", "calendar", {}),
                             ("draft_daily_notes", "photo_status", {}), ("note_dossier", "photo_results", {})):
        tools = box(engine, "note" if name in ROLE_TOOLS["note"] else "consult", fail=fail)
        with pytest.raises(RuntimeError, match="도구 장애 주입"):
            tools.call(name, args)
        fault = tools.trace.tools[-1]
        assert fault["tool"] == fail and fault["status"] == "error" and fault["error_class"] == "RuntimeError"
        assert not tools.trace.cards and not tools.trace.calls
