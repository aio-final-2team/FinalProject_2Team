"""[TEST] 실제 상담·점검·알림 경로에서 식별자와 수치만 기록한다."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from app.core.pii_fields import event_query
from sqlalchemy.exc import IntegrityError, OperationalError

from agents import consultations
from app.api.schemas.consultation_notes import ConsultationNoteEdit
from app.core import config, consultation_notes as core, jobs
from app.core.log_policy import edit_metrics, fingerprint
from app.core.request_id import active_trace_id
from app.core.schedule import KST
from app.maintenance import purge_org, purge_withdrawn
from app.mock import seed
from app.modules.notifications import delivery
from tests.integration.db.test_a_schedule import booked as booked, document
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_mt_base_calls import sdk as sdk, response
from tests.integration.db.test_notification_delivery import NOW, insert, notice
from tests.integration.db.test_purge import agent_records, records

PRIVATE = "[TEST] 비공개 상담"
EDIT = "[TEST] 직접 고친 내용"
FINAL = "[TEST] 확정한 내용"
AUDIO = (consultations.FIXTURES / "consult-01.mp3").read_bytes()


@pytest.fixture(params=[("legacy", "basic"), ("a", "debug")])
def consultation(booked, monkeypatch, request):
    design, level = request.param
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design, log_detail=level))
    bid, teacher = booked
    token = active_trace_id.set("test-consultation")
    try:
        pending = core.upload(teacher, bid, AUDIO, True)
        assert pending["status"] == "pending"
        yield bid, teacher, pending["id"]
    finally:
        active_trace_id.reset(token)


def events(db, key):
    with db.connect() as conn:
        rows = conn.execute(event_query("""SELECT id,org_id,request_id,card_id,actor_type,actor_id,agent_name,
            action,from_status,to_status,created_at,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail
            FROM events ORDER BY id""")).mappings()
        return [row for row in rows if row['detail'].get('note_id') == str(key)]


def test_upload_edit_confirm_is_private_and_idempotent(seeded_db, consultation):
    bid, teacher, key = consultation
    jobs.run_consultation_note(key)
    note = core.detail(teacher, bid)
    assert note["status"] == "draft"
    original = note["ai_original"]["content"]
    edited = dict(original, summary=EDIT)
    final = dict(edited, parent_concerns=[FINAL])
    assert core.update(teacher, bid, ConsultationNoteEdit(content=edited))["status"] == "draft"
    assert core.update(teacher, bid, ConsultationNoteEdit(content=edited))["status"] == "draft"
    confirm = ConsultationNoteEdit(content=final, confirm=True)
    result = core.update(teacher, bid, confirm)
    assert core.update(teacher, bid, confirm) == result
    assert result["confirmed_by"] == teacher.id
    rows = events(seeded_db, key)
    assert [r.action for r in rows] == ["consultation_note_uploaded", "consultation_note_edited",
                                        "consultation_note_confirmed"]
    assert [(r.from_status, r.to_status) for r in rows] == [(None, "pending"), ("draft", "draft"), ("draft", "confirmed")]
    assert all(r.actor_type == "user" and r.actor_id == teacher.id and r.org_id == seed.ORG for r in rows)
    assert all(r.request_id is None and r.card_id is None and r.detail["booking_id"] == str(bid)
               and r.detail["trace_id"] == "test-consultation" for r in rows)
    assert all(p not in str(rows) for p in (EDIT, FINAL, "기침약", original["summary"], "consultations/"))
    uploaded, changed, confirmed = (r.detail for r in rows)
    assert "edit" not in uploaded and "edit" not in changed
    assert changed["changed_fields"] == ["summary"]
    assert changed["edit_distance"] == edit_metrics(original, edited)["edit_distance"]
    assert (changed["chars_before"], changed["chars_after"]) == (fingerprint(original)["chars"], fingerprint(edited)["chars"])
    with seeded_db.connect() as conn:
        drafted = conn.scalar(text("SELECT drafted_at FROM consultation_notes WHERE id=:key"), dict(key=key))
        assert not conn.scalar(text("SELECT count(*) FROM notifications"))
        assert not conn.scalar(text("SELECT count(*) FROM ai_runs"))
    assert drafted and confirmed["feature"] == "consultation_note"
    assert confirmed["classroom_id"] == str(seed.CLASS_STAR)
    assert confirmed["edit"] == edit_metrics(original, final, drafted, result["confirmed_at"])


def test_legacy_draft_without_timestamp_or_classroom(seeded_db, booked, monkeypatch):
    bid, teacher = booked
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    note = core.upload(teacher, bid, AUDIO, True)
    jobs.run_consultation_note(note["id"])
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE consultation_notes SET drafted_at=NULL WHERE id=:id"), dict(id=note["id"]))
        conn.execute(text("""
            UPDATE requests SET classroom_id=NULL WHERE id=(SELECT request_id FROM consultation_bookings WHERE id=:id)
        """), dict(id=bid))
    content = core.detail(teacher, bid)["content"]
    result = core.update(teacher, bid, ConsultationNoteEdit(content=content, confirm=True))
    assert result["status"] == "confirmed" and "drafted_at" not in result
    uploaded, confirmed = events(seeded_db, note["id"])
    assert confirmed.detail["classroom_id"] is None
    assert confirmed.detail["edit"]["seconds_draft_to_confirm"] is None
    assert confirmed.detail["edit"]["unchanged"] and confirmed.detail["edit"]["edit_distance"] == 0
    assert content["summary"] not in str((uploaded, confirmed)) and "기침약" not in str(confirmed)


def test_consultation_model_context(seeded_db, consultation, monkeypatch, sdk):
    bid, teacher, key = consultation
    monkeypatch.setattr(core, "settings", replace(core.settings, consultation_analyzer="openai"))
    sdk.audio.transcriptions.create.return_value = SimpleNamespace(text=PRIVATE)
    data = dict(summary=FINAL, parent_concerns=[], agreed_actions=[], sensitive_mentions=[], follow_up_date=None)
    sdk.chat.completions.create.return_value = response(json.dumps(data, ensure_ascii=False))
    jobs.run_consultation_note(key)
    assert core.detail(teacher, bid)["content"] == data
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT * FROM ai_runs ORDER BY created_at")).mappings().all()
    assert [(r.feature, r.role) for r in rows] == [("consultation", "transcribe"), ("consultation", "summary")]
    assert all((r.target_type, r.target_id, r.child_id, r.org_id) ==
               ("consultation_note", str(key), seed.CHILD, seed.ORG) for r in rows)
    assert rows[0].trace_id and rows[0].trace_id == rows[1].trace_id
    assert rows[0].input_chars == len(AUDIO) and rows[0].output_sha == fingerprint(PRIVATE)["sha"]
    assert rows[1].completion_tokens == 7 and all(r.outcome == "ok" for r in rows)
    assert PRIVATE not in str(rows) and FINAL not in str(rows)


def test_failed_transcription_and_reupload(seeded_db, consultation, monkeypatch, sdk):
    bid, teacher, key = consultation
    monkeypatch.setattr(core, "settings", replace(core.settings, consultation_analyzer="openai"))
    sdk.audio.transcriptions.create.side_effect = TimeoutError(PRIVATE)
    jobs.run_consultation_note(key)
    assert core.detail(teacher, bid)["status"] == "failed"
    assert not sdk.chat.completions.create.called
    new = core.upload(teacher, bid, AUDIO, True)
    with seeded_db.connect() as conn:
        row = conn.execute(text("SELECT * FROM ai_runs")).mappings().one()
    assert (row.feature, row.role, row.target_id, row.outcome) == ("consultation", "transcribe", str(key), "failed")
    assert row.error_type == "TimeoutError" and PRIVATE not in str(row)
    again, = events(seeded_db, new["id"])
    assert again.action == "consultation_note_uploaded" and again.from_status == "failed"
    assert new["id"] != key and PRIVATE not in str(again)


def test_resolution_only_by_verifying_director(seeded_db):
    old, _ = upload(f"{EVENT} 2026-12-23(금) {PRIVATE}")
    with seeded_db.begin() as conn:
        _, _, pending = document(conn, old)
    new, _ = upload(f"{EVENT} 2026-12-23(수) {PRIVATE}", old=old["id"])
    with pytest.raises(PermissionError), seeded_db.begin() as conn:
        document(conn, new, confirmed_by=seed.TEACHER)
    with seeded_db.begin() as conn:
        _, _, saved = document(conn, new, confirmed_by=seed.DIRECTOR)
        rows = {r.id: r for r in conn.execute(text("SELECT * FROM event_checks")).mappings()}
        assert rows[pending]["resolved_at"] and rows[pending].get("resolved_by") == seed.DIRECTOR
        assert rows[saved]["resolved_at"] is None and rows[saved]["resolved_by"] is None
        assert PRIVATE not in str(rows)
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.execute(text("UPDATE event_checks SET resolved_by=gen_random_uuid() WHERE id=:id"), dict(id=pending))


@pytest.mark.parametrize("error,code", [
    (TimeoutError(PRIVATE), "DELIVERY_TIMEOUT"),
    (ConnectionError(PRIVATE), "DELIVERY_CONNECTION"),
    (OperationalError(PRIVATE, {}, Exception(PRIVATE)), "DELIVERY_OPERATIONAL"),
    (IntegrityError(PRIVATE, {}, Exception(PRIVATE)), "DELIVERY_INTEGRITY"),
])
def test_failure_codes_preserve_retry(seeded_db, monkeypatch, error, code):
    nid = insert(seeded_db, key=PRIVATE)

    def fail(*args):
        raise error

    monkeypatch.setattr(delivery, "_deliver", fail)
    assert delivery.deliver_pending(NOW) == 0
    row = notice(seeded_db, nid)
    assert row["last_error"] == code
    assert row["status"] == "pending" and row["next_attempt_at"] == NOW + timedelta(seconds=60)
    with seeded_db.connect() as conn:
        event = conn.execute(event_query("SELECT id,org_id,request_id,card_id,actor_type,actor_id,agent_name,action,from_status,to_status,created_at,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='tool_failed'")).mappings().one()
    assert event.detail == dict(notification_id=nid, code=code, attempts=1)
    assert PRIVATE not in str(event) and PRIVATE not in row["last_error"]


@pytest.mark.parametrize("retry", [False, True])
def test_work_hours_delay_is_recorded_once(seeded_db, monkeypatch, retry):
    friday = datetime(2026, 12, 4, 17, 59, 30, tzinfo=KST)
    monday = datetime(2026, 12, 7, 9, tzinfo=KST)
    now = friday if retry else friday + timedelta(minutes=1)
    nid = insert(seeded_db, key=PRIVATE, recipient=seed.TEACHER, after=friday)

    def fail(*args):
        raise TimeoutError(PRIVATE)

    with monkeypatch.context() as patch:
        patch.setattr(delivery, "_deliver", fail)
        assert delivery.deliver_pending(now) == delivery.deliver_pending(now) == 0
    row = notice(seeded_db, nid)
    assert row["deliver_after"] == friday and row["next_attempt_at"] == monday
    assert row["attempts"] == int(retry) and row["status"] == "pending"
    assert delivery.deliver_pending(monday) == 1
    with seeded_db.connect() as conn:
        rows = conn.execute(event_query("SELECT id,org_id,request_id,card_id,actor_type,actor_id,agent_name,action,from_status,to_status,created_at,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='notification_deferred'")).mappings().all()
    assert len(rows) == 1
    detail = rows[0].detail
    assert detail["code"] == "OUTSIDE_WORK_HOURS" and detail["notification_id"] == nid
    assert detail["attempts"] == int(retry) and datetime.fromisoformat(detail["next_attempt_at"]) == monday
    assert PRIVATE not in str(rows) and rows[0].actor_type == "system"


def test_audit_columns_follow_retention_and_qa_deletion(seeded_db, tmp_path):
    with seeded_db.begin() as conn:
        old, other = records(conn, tmp_path)
        key = agent_records(conn, old)
        conn.execute(text("UPDATE consultation_notes SET drafted_at=now()"), key)
        conn.execute(text("""
            UPDATE event_checks SET resolved_at=now(),resolved_by=:director WHERE dispatch_id=:event_work
        """), dict(key, director=seed.DIRECTOR))
        conn.execute(text("UPDATE agent_dispatch SET child_id=:child WHERE id=:event_work"), key)
        conn.execute(text("UPDATE children SET withdrawn_at=now()-interval '366 days' WHERE id=:child"), key)
        with conn.begin_nested() as withdrawal:
            assert purge_withdrawn.run(conn, key["child"]) is not None
            assert not conn.scalar(text("SELECT count(*) FROM event_checks"))
            assert not conn.scalar(text("SELECT id FROM consultation_notes WHERE booking_id=:booking"), key)
            assert conn.scalar(text("SELECT drafted_at FROM consultation_notes WHERE booking_id=:booking"), other)
            withdrawal.rollback()
        assert conn.scalar(text("SELECT resolved_by FROM event_checks")) == seed.DIRECTOR
        counts = purge_org.delete_in(conn, seed.ORG, [])
        assert counts["event_checks"] == 1 and counts["consultation_notes"] == 2
