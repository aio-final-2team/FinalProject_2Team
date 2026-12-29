"""[TEST] 같은 DB에서 네 업무의 A → legacy → A 전환과 진행 중 사건을 확인한다."""

from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import Mock
from uuid import UUID, uuid4

import anyio
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import text

from agents import consultations as analysis
from app import backend
from app.api.schemas.actions import BookingIn, NoteDraftIn, NotePatchIn, SlotChoicesIn
from app.api.schemas.consultation_notes import ConsultationNoteEdit
from app.api.schemas.daily_records import DailyRecordIn
from app.core import consultation_notes as summaries, jobs, media, users
from app.core import class_photos as photo_rules
from app.core.schedule import KST
from app.core.auth import issue_token
from app.main import app
from app.mock import seed
from app.modules.cards import cards, card_views
from app.modules.consultations import notes as consultation_notes
from app.modules.daily_notes import notes, runner as note_runner
from app.modules.daily_records import records
from app.modules.documents import ingest
from app.modules.orchestration import entry, review_actions, store
from app.modules.photos import class_photos
from app.modules.requests import runner
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_a_sources import compared
from tests.integration.db.test_consultations import future_day
from tools.eval_a_mentor7 import final_actions


def rows(engine, sql, **params):
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(text(sql), params).mappings()]


def request(user, kind, body):
    tasks = BackgroundTasks()
    req, created = backend.request_actions.create(
        user, background_tasks=tasks, type=kind, body=body, child_id=seed.CHILD,
        client_request_id=str(uuid4()), previous_request_id=None, trace_id="[TEST] toggle")
    assert created and len(tasks.tasks) == 1
    return req["id"], tasks


def start_flows(engine, phase, teacher, parent):
    """HTTP 라우트와 같은 업무 함수·작업 전달을 쓰되 실제 백그라운드 실행만 기다린다."""
    day = datetime.now(KST).date() - timedelta(days=phase)
    rid, request_tasks = request(parent, "inquiry", "[TEST] 준비물이 궁금해요")
    records.create(teacher, seed.CLASS_STAR, DailyRecordIn(
        child_id=seed.CHILD, note_date=day, body="[TEST] 블록으로 집을 만들었어요"))
    note_tasks = BackgroundTasks()
    draft, created = notes.draft(teacher, NoteDraftIn(
        classroom_id=seed.CLASS_STAR, note_date=day, activities="[TEST] 블록 놀이", supplies=""), note_tasks)
    assert created and len(note_tasks.tasks) == 1
    data = media.clean(seed.profile_photo(seed.CHILD).read_bytes())
    photo_rules.validate_image(data)
    photo, = class_photos.create(teacher, seed.CLASS_STAR, day, [(data, media.inspect(data), [])])
    photo_tasks = BackgroundTasks()
    jobs.dispatch("class_photo", photo["id"], photo_tasks)

    # 후보 접수·보호자 선택·담임 확정까지 실제 버튼 함수를 거친다.
    consult, tasks = request(parent, "consultation", f"[TEST] {future_day()} 상담 희망")
    anyio.run(tasks)
    slot_card, = rows(engine, "SELECT id,version FROM cards WHERE request_id=:id", id=consult)
    slot, = rows(engine, """
        SELECT id FROM consultation_slots WHERE card_id=:id AND status='proposed' ORDER BY rank LIMIT 1
    """, id=slot_card["id"])
    backend.request_actions.choices(parent, consult, SlotChoicesIn(slot_ids=[slot["id"]]))
    booked = cards.book(teacher, slot_card["id"], BookingIn(version=slot_card["version"], slot_id=slot["id"]))
    assert booked["request"]["status"] == "sent_or_booked"
    booking_id = booked["booking"]["id"]
    recording = summaries.upload(teacher, booking_id, (analysis.FIXTURES / "consult-01.mp3").read_bytes(), True)
    summary_tasks = BackgroundTasks()
    jobs.dispatch("consultation_note", recording["id"], summary_tasks)
    return dict(day=day, request=rid, request_tasks=request_tasks, daily_note=UUID(str(draft["input_id"])),
                note_tasks=note_tasks, photo=photo["id"], photo_tasks=photo_tasks,
                consult_request=consult, slot_card=slot_card["id"], consult_prep=booking_id,
                consult_summary=recording["id"], summary_tasks=summary_tasks)


def sources(flow):
    return [("request", flow["request"]), ("daily_note", flow["daily_note"]), ("photo", flow["photo"]),
            ("request", flow["consult_request"]), ("consult_prep", flow["consult_prep"]),
            ("consult_summary", flow["consult_summary"])]


def assert_design(engine, flow, design, *, finished):
    """legacy 사건에 A 행이 생기거나 A 사건에 옛 카드가 추가되는 것을 둘 다 잡는다."""
    with engine.connect() as conn:
        for kind, source in sources(flow):
            assert store.started_design(conn, kind, source) == design, (kind, source, design)
            dispatches = conn.execute(text("""
                SELECT id,seq,status,input_version,work_type FROM agent_dispatch
                WHERE source_kind=:kind AND source_id=:id ORDER BY seq NULLS FIRST
            """), dict(kind=kind, id=str(source))).mappings().all()
            if design == "legacy":
                assert not dispatches, (kind, source)
                continue
            done = finished or source == flow["consult_request"]
            assert len(dispatches) == (2 if done else 1), (kind, dispatches)
            assert [d["seq"] for d in dispatches] == ([None, 1] if done else [None])
            assert all(d["status"] == ("done" if done else "open") for d in dispatches), (kind, dispatches)
            reviews = conn.execute(text("""
                SELECT r.* FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
                WHERE d.source_kind=:kind AND d.source_id=:id
            """), dict(kind=kind, id=str(source))).mappings().all()
            children = len(notes.classroom_children(users.get_user(seed.TEACHER), seed.CLASS_STAR)["items"])
            expected = (children if kind == "daily_note" else 1) if done else 0
            assert len(reviews) == expected, (kind, reviews)
            assert len({(r["dispatch_id"], r["kind"], r["purpose"], r["child_id"]) for r in reviews}) == expected
            if done:
                if kind == "daily_note":
                    assert all(r["daily_note_id"] and r["card_id"] for r in reviews)
                    assert len({r["card_id"] for r in reviews}) == 1
                elif kind == "consult_summary":
                    assert reviews[0]["consultation_note_id"] == source and reviews[0]["card_id"] is None
                elif kind in ("photo", "consult_prep"):
                    assert reviews[0]["card_id"] is None
                else:
                    assert reviews[0]["card_id"]


def snapshot(engine, flow):
    """처리 완료 뒤 중복 전달이 기존 ID·상태·판·참조를 바꾸지 않았는지 비교한다."""
    result = []
    for kind, source in sources(flow):
        result.extend(rows(engine, """
            SELECT d.id,d.seq,d.status,d.attempt,r.id AS review_id,r.version,r.status AS review_status,
                   r.card_id,r.daily_note_id,r.consultation_note_id
            FROM agent_dispatch d LEFT JOIN agent_reviews r ON r.dispatch_id=d.id
            WHERE d.source_kind=:kind AND d.source_id=:id ORDER BY d.seq,r.id
        """, kind=kind, id=str(source)))
    for sql, params in [
        ("SELECT id,kind,status,version FROM cards WHERE request_id=ANY(:ids) OR subject_id=:input ORDER BY id",
         dict(ids=[flow["request"], flow["consult_request"]], input=flow["daily_note"])),
        ("SELECT id,status,version FROM daily_notes WHERE input_id=:id ORDER BY id", dict(id=flow["daily_note"])),
        ("SELECT id,status,content,confirmed_at FROM consultation_notes WHERE id=:id", dict(id=flow["consult_summary"])),
        ("SELECT id,status,published_at FROM class_photos WHERE id=:id", dict(id=flow["photo"])),
        ("SELECT id,decision,child_id FROM class_photo_faces WHERE photo_id=:id ORDER BY id", dict(id=flow["photo"])),
        ("SELECT id,status FROM consultation_bookings WHERE request_id=:id", dict(id=flow["consult_request"])),
        ("SELECT id FROM approvals WHERE card_id=:id ORDER BY id", dict(id=flow["slot_card"])),
    ]:
        result.extend(rows(engine, sql, **params))
    return result


def visible_results(engine, flow, teacher, design):
    reply, = rows(engine, "SELECT id,kind,status FROM cards WHERE request_id=:id", id=flow["request"])
    assert (reply["kind"], reply["status"]) == ("reply_draft", "pending")
    assert card_views.detail(teacher, reply["id"])["card"]["id"] == reply["id"]
    batch, = rows(engine, "SELECT id,kind FROM cards WHERE subject_id=:id", id=flow["daily_note"])
    assert batch["kind"] == "daily_note"
    assert card_views.detail(teacher, batch["id"])["card"]["id"] == batch["id"]
    with engine.connect() as conn:
        view = notes.batch_view(conn, flow["daily_note"], seed.ORG)
    assert view["draft_status"] == "succeeded"
    assert all(child["status"] == "ready" for child in view["children"])
    photo, = [p for p in class_photos.day(teacher, seed.CLASS_STAR, flow["day"])["items"] if p["id"] == flow["photo"]]
    assert photo["status"] == "ready"
    booking, = rows(engine, "SELECT id,status FROM consultation_bookings WHERE request_id=:id", id=flow["consult_request"])
    assert booking == dict(id=flow["consult_prep"], status="confirmed")
    assert len(rows(engine, "SELECT id FROM approvals WHERE card_id=:id", id=flow["slot_card"])) == 1
    assert summaries.detail(teacher, booking["id"])["status"] == "confirmed"
    # 수명주기 점검 작업을 별도로 띄우지 않고 실제 라우트·직렬화의 HTTP 500도 검사한다.
    client = TestClient(app, raise_server_exceptions=False)
    try:
        for path in (f"cards/{reply['id']}", f"cards/{batch['id']}",
                     f"classrooms/{seed.CLASS_STAR}/class-photos?taken_on={flow['day']}",
                     f"consultations/{booking['id']}/note", "staff/reviews?size=100"):
            response = client.get(f"/api/v1/{path}", headers={"Authorization": f"Bearer {issue_token(teacher)}"})
            assert response.status_code == 200, (path, response.status_code, response.text)
    finally:
        client.close()
    # 사진·상담 준비는 교직원 검토 화면으로 간다.
    for kind, source in [("photo", flow["photo"]), ("consult_prep", flow["consult_prep"])]:
        review_ids = {r["id"] for r in rows(engine, """
            SELECT r.id FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            WHERE d.source_kind=:kind AND d.source_id=:id
        """, kind=kind, id=str(source))}
        screen = review_actions.listing(teacher, None, seed.CLASS_STAR, 1, 100)
        assert len(review_ids & {r["id"] for r in screen["items"]}) == int(design == "a")


def finish_flows(engine, flow, teacher, design, legacy_request, legacy_summary):
    expected_actions = final_actions(engine)
    legacy_request.reset_mock()
    legacy_summary.reset_mock()
    anyio.run(flow["request_tasks"])
    anyio.run(flow["note_tasks"])
    anyio.run(flow["photo_tasks"])
    assert entry.run_source("consult_prep", flow["consult_prep"]) == (design == "a")
    anyio.run(flow["summary_tasks"])
    assert legacy_request.call_count == legacy_summary.call_count == int(design == "legacy")
    assert final_actions(engine) == expected_actions
    assert_design(engine, flow, design, finished=True)

    before = snapshot(engine, flow)
    runner.run_request(flow["request"])
    note_runner.run_daily_note_drafts(flow["daily_note"])
    class_photos.run(flow["photo"])
    entry.run_source("consult_prep", flow["consult_prep"])
    jobs.run_consultation_note(flow["consult_summary"])
    assert snapshot(engine, flow) == before
    assert final_actions(engine) == expected_actions
    assert_design(engine, flow, design, finished=True)

    # 알림장과 상담 기록의 확정은 사람 함수만 호출한다. 발송·공개는 하지 않는다.
    for note in rows(engine, "SELECT id,version,open_checks FROM daily_notes WHERE input_id=:id", id=flow["daily_note"]):
        result = notes.patch(teacher, note["id"], NotePatchIn(
            version=note["version"], confirm=True, resolved_checks=[c["id"] for c in note["open_checks"]]))
        assert result["note"]["status"] == "ready"
    summary = summaries.detail(teacher, flow["consult_prep"])
    assert summary["status"] == "draft" and summary["failure_reason"] is None
    assert summaries.update(teacher, flow["consult_prep"], ConsultationNoteEdit(
        content=summary["content"], confirm=True))["status"] == "confirmed"
    visible_results(engine, flow, teacher, design)
    before = snapshot(engine, flow)
    note_runner.run_daily_note_drafts(flow["daily_note"])
    jobs.run_consultation_note(flow["consult_summary"])
    assert snapshot(engine, flow) == before


def test_a_legacy_a_four_flows(seeded_db, monkeypatch, tmp_path, caplog):
    """12개 흐름은 DB를 비우거나 대역 저장소로 바꾸지 않고 같은 판에서 끝난다."""
    monkeypatch.setenv("RUN_IN", "api")
    monkeypatch.setenv("DATA_BACKEND", "db")
    monkeypatch.setenv("REQUEST_AGENT", "app.modules.requests.agent_stub:run_request")
    monkeypatch.setenv("DAILY_NOTE_WRITER", "app.modules.daily_notes.stub_writer:write")
    monkeypatch.setenv("CONSULTATION_ANALYZER", "stub")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(summaries, "_repo", lambda: consultation_notes)
    # 사진의 외부 모델만 대역으로 바꾸고 업로드·권한·동의·분석 저장·검토는 그대로 둔다.
    monkeypatch.setattr(photo_rules, "detect", lambda data: (200.0, []))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, data_backend="db", run_in="api"))
    monkeypatch.setattr(runner, "settings", replace(runner.settings, request_agent="app.modules.requests.agent_stub:run_request"))
    monkeypatch.setattr(note_runner, "settings", replace(note_runner.settings, daily_note_writer="app.modules.daily_notes.stub_writer:write"))
    monkeypatch.setattr(summaries, "settings", replace(summaries.settings, consultation_analyzer="stub"))
    legacy_request, legacy_summary = Mock(wraps=runner._start_agent), Mock(wraps=summaries.run)
    monkeypatch.setattr(runner, "_start_agent", legacy_request)
    monkeypatch.setattr(summaries, "run", legacy_summary)
    teacher, parent = users.get_user(seed.TEACHER), users.get_user(seed.PARENT)

    # 문의에 실제 활성 근거를 준비해 정상 완료를 검사한다. 근거 없음 보류를 성공으로 세지 않는다.
    switch(monkeypatch, "legacy")
    document, created = ingest.upload(users.get_user(seed.DIRECTOR), "[TEST] 준비물.txt",
        "[TEST] 준비물은 물통이에요.".encode(), "notice", "all", [seed.CLASS_STAR], datetime.now(KST).date(), None)
    assert created and document["ingest_status"] == "succeeded" and document["status"] == "active"
    compared(document["id"])
    switch(monkeypatch, "a")
    first = start_flows(seeded_db, 0, teacher, parent)
    assert_design(seeded_db, first, "a", finished=False)
    switch(monkeypatch, "legacy")
    old = start_flows(seeded_db, 1, teacher, parent)
    assert_design(seeded_db, old, "legacy", finished=False)
    finish_flows(seeded_db, first, teacher, "a", legacy_request, legacy_summary)
    switch(monkeypatch, "a")
    finish_flows(seeded_db, old, teacher, "legacy", legacy_request, legacy_summary)
    last = start_flows(seeded_db, 2, teacher, parent)
    assert_design(seeded_db, last, "a", finished=False)
    finish_flows(seeded_db, last, teacher, "a", legacy_request, legacy_summary)
    # 마지막 전환 뒤에도 먼저 끝낸 사건의 출발 경로와 결과가 보존된다.
    for flow, design in [(first, "a"), (old, "legacy"), (last, "a")]:
        assert_design(seeded_db, flow, design, finished=True)
        visible_results(seeded_db, flow, teacher, design)
    assert not [record for record in caplog.records if record.levelname in ("ERROR", "CRITICAL")]
