"""알림장 초안 작업이 실패한 뒤 같은 반 묶음 카드에 incident 이력이 쌓이고 정상 복구·대체 응답·사람 이관으로 집계되는지 본다."""

from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Event

from fastapi import BackgroundTasks
from sqlalchemy import text

from app.api.schemas.actions import NoteDraftIn
from app.core import config, users
from app.core.auth import issue_token
from app.modules.daily_notes import notes as db_notes
from app.modules.daily_notes.day_close_tools import DayCloseToolbox

from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import runner, stub_writer
from tests.integration.db.test_daily_notes_runner import (
    BASE, batch, design_a as design_a, draft, notes, set_writer, teacher as teacher,
)
from tools.daily_note_recovery import summarize


def history(engine, input_id):
    with engine.connect() as connection:
        return connection.execute(text("""
            SELECT e.action, e.actor_type, e.actor_id, e.detail FROM events e
            JOIN cards c ON (c.id,c.org_id)=(e.card_id,e.org_id)
            WHERE c.subject_type='daily_note_batch' AND c.subject_id=:id ORDER BY e.id
        """), {"id": input_id}).mappings().all()


def summary(engine):
    now = datetime.now(KST)
    with engine.connect() as connection:
        return summarize(connection, now - timedelta(days=1), now + timedelta(days=1))


def test_timeout_then_regenerate_is_one_recovered_incident_with_times(db_client, teacher, seeded_db, monkeypatch):
    release = Event()

    def slow(payload):
        assert release.wait(15)
        return stub_writer.write(payload)

    timeout = runner.settings.daily_note_writer_timeout
    set_writer(monkeypatch, slow)
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer_timeout=0.05))
    try:
        input_id = draft(db_client, teacher).json()["input_id"]
    finally:
        release.set()
    set_writer(monkeypatch, stub_writer.write)
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer_timeout=timeout))
    assert db_client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher).status_code == 202
    rows = history(seeded_db, input_id)
    assert [(r["action"], r["actor_type"]) for r in rows] == [
        ("tool_failed", "system"), ("agent_requeued", "user"), ("drafted", "agent")]
    failed, requeued, drafted = (r["detail"] for r in rows)
    detection = failed.pop("detection_ms")
    assert failed.pop("trigger") == "initial" and failed.pop("queue_wait_ms") >= 0
    assert detection >= 50
    with seeded_db.connect() as connection:
        expected_ids = sorted(str(row[0]) for row in connection.execute(text(
            "SELECT id FROM children WHERE classroom_id=:class"), {"class": seed.CLASS_STAR}))
    assert failed == {"incident_id": input_id, "detected_failure": "writer_timeout", "retry_count": 0,
                      "fallback_used": False, "validation_result": "job_failed", "recovery_status": "pending",
                      "target_child_ids": expected_ids}
    assert requeued == {"incident_id": input_id, "selected_strategy": "retry_by_teacher", "retry_count": 0,
                        "trigger": "teacher_regenerate"}
    assert rows[1]["actor_id"] == seed.TEACHER
    with seeded_db.connect() as connection:
        needs_check = connection.scalar(text("SELECT count(*) FROM daily_notes WHERE status='needs_check'"))
    duration = drafted.pop("duration_ms")
    queue_wait = drafted.pop("queue_wait_ms")
    assert queue_wait >= 0 and drafted.pop("detection_ms") >= 0
    assert drafted.pop("trigger") == "teacher_regenerate"
    assert drafted == {"incident_id": input_id, "retry_count": 0, "saved": 20, "needs_check": needs_check,
                       "draft_failed": 0, "fallback_used": False, "validation_result": "all_children_passed",
                       "recovery_status": "recovered"}
    result = summary(seeded_db)
    assert result["incidents"] == [{
        "incident_id": input_id, "detected_failure": "writer_timeout", "selected_strategy": "retry_by_teacher",
        "retry_count": 0, "fallback_used": False, "recovery_status": "recovered",
        "validation_result": "all_children_passed", "duration_ms": duration, "detection_ms": detection,
        "trigger": "teacher_regenerate", "queue_wait_ms": queue_wait}]
    assert (result["recovered"], result["fallback"], result["handed_off"], result["pending"]) == (1, 0, 0, 0)
    assert result["by_strategy"] == {"retry_by_teacher": {"recovered": 1}}
    assert result["recovery_rate"] == 1 and result["duration_ms"] == (duration, duration) and duration >= 0
    assert result["detection_ms"] == (detection, detection)


def test_failed_retry_is_handed_off_then_partial_template_is_fallback(db_client, teacher, seeded_db, monkeypatch):
    def broken(payload):
        raise RuntimeError("[TEST] 모델 일시 실패")

    set_writer(monkeypatch, broken)
    input_id = draft(db_client, teacher).json()["input_id"]
    assert summary(seeded_db)["pending"] == 1
    path = f"{BASE}/daily-notes/drafts/{input_id}/regenerate"
    assert db_client.post(path, headers=teacher).status_code == 202
    rows = history(seeded_db, input_id)
    assert [r["detail"]["retry_count"] for r in rows] == [0, 0, 0]
    assert rows[2]["detail"]["detected_failure"] == "writer_error"
    result = summary(seeded_db)
    assert (result["recovered"], result["fallback"], result["handed_off"], result["recovery_rate"]) == (0, 0, 1, 0)
    assert result["duration_ms"] is None

    # 다음 시도에서 두 아이만 아이별 초안이 실패하면 템플릿으로 저장되고, 그 두 아이는 담임이 직접 쓴다.
    def partial(payload):
        rows = stub_writer.write(payload)
        return [stub_writer.failed_child(payload, c) if i < 2 else r
                for i, (c, r) in enumerate(zip(payload["children"], rows, strict=True))]

    set_writer(monkeypatch, partial)
    assert db_client.post(path, headers=teacher).status_code == 202
    drafted = history(seeded_db, input_id)[-1]["detail"]
    assert (drafted["retry_count"], drafted["saved"], drafted["draft_failed"]) == (0, 20, 2)
    assert (drafted["fallback_used"], drafted["validation_result"], drafted["recovery_status"]) == (
        True, "some_children_template", "fallback")
    result = summary(seeded_db)
    assert result["incidents"][0]["selected_strategy"] == "retry_by_teacher+template_fallback"
    assert result["by_strategy"] == {"retry_by_teacher+template_fallback": {"fallback": 1}}
    assert (result["recovered"], result["fallback"], result["handed_off"], result["handed_children"]) == (0, 1, 0, 2)
    assert result["recovery_rate"] == 0 and result["duration_ms"] == (drafted["duration_ms"],) * 2


def all_templates(payload):
    return [stub_writer.failed_child(payload, child) for child in payload["children"]]


def clean_drafts(payload):
    rows = stub_writer.write(payload)
    for row in rows:
        row["open_checks"] = []
    return rows


def test_all_templates_are_failed_incident_and_children_recover_only_after_clean_draft(
        db_client, teacher, seeded_db, monkeypatch):
    set_writer(monkeypatch, all_templates)
    input_id = draft(db_client, teacher).json()["input_id"]
    result = summary(seeded_db)
    assert len(result["incidents"]) == 1 and result["incidents"][0]["detected_failure"] == "all_children_template"
    assert result["handed_off"] == 1 and result["recovery_rate"] == 0 and result["handed_children"] == 20
    children = result["child_recovery"]
    assert (children["targets"], children["recovered"], children["not_retried"]) == (20, 0, 20)
    assert children["automatic_targets"] == 20 and children["automatic_recovery_rate"] == 0
    assert children["duration_ms"] is None

    # 교사가 한 아이를 직접 쓰고 확인한 것은 AI 복구가 아니다. 해당 아이는 재생성에서도 보호된다.
    from tests.integration.db.test_daily_notes_runner import notes
    target = notes(db_client, teacher)[0]
    assert db_client.patch(f"{BASE}/daily-notes/{target['id']}", headers=teacher, json={
        "content": target["content"], "confirm": True,
        "resolved_checks": [c["id"] for c in target["open_checks"]]}).status_code == 200
    set_writer(monkeypatch, stub_writer.write)
    path = f"{BASE}/daily-notes/drafts/{input_id}/regenerate"
    assert db_client.post(path, headers=teacher).status_code == 202
    children = summary(seeded_db)["child_recovery"]
    passing = {n["child_id"] for n in notes(db_client, teacher) if n["status"] == "draft"}
    assert children["targets"] == 20 and children["recovered"] == len(passing)
    assert {c["child_id"] for c in children["children"] if c["recovery_status"] == "recovered"} == passing
    assert children["teacher_regenerate"] == 20 and children["duration_ms"]["mean"] >= 0
    assert children["automatic_recovery_rate"] is None
    assert db_client.post(path, headers=teacher).status_code == 202
    assert summary(seeded_db)["child_recovery"]["targets"] == 20


def test_automatic_retry_count_and_recovery_time_exclude_teacher_and_queue_wait(
        db_client, teacher, seeded_db, monkeypatch):
    set_writer(monkeypatch, all_templates)
    input_id = draft(db_client, teacher).json()["input_id"]
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE events SET created_at=clock_timestamp()-interval '120 seconds'"))
        connection.execute(text("UPDATE daily_note_inputs SET draft_status='queued' WHERE id=:id"), {"id": input_id})
        runner.requeued(connection, input_id, "system")
        connection.execute(text("""
            UPDATE cards SET draft=draft || jsonb_build_object('draft_queued_at',clock_timestamp()-interval '30 seconds')
            WHERE subject_id=:id
        """), {"id": input_id})
    set_writer(monkeypatch, clean_drafts)
    runner.run_daily_note_drafts(input_id)
    result = summary(seeded_db)
    incident = result["incidents"][0]
    assert incident["retry_count"] == 1 and incident["trigger"] == "auto_retry"
    assert 30000 <= incident["queue_wait_ms"] < 35000
    assert 88000 <= incident["duration_ms"] < 95000
    children = result["child_recovery"]
    assert children["targets"] == children["recovered"] == children["automatic_targets"] == 20
    assert children["automatic_recovery_rate"] == 1
    assert 88000 <= children["duration_ms"]["mean"] < 95000
    assert db_client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher).status_code == 202
    assert history(seeded_db, input_id)[-1]["detail"]["retry_count"] == 1
    assert summary(seeded_db)["incidents"][0]["retry_count"] == 1


def test_legacy_all_template_history_counts_failure_without_inventing_child_recovery(
        db_client, teacher, seeded_db, monkeypatch):
    set_writer(monkeypatch, all_templates)
    input_id = draft(db_client, teacher).json()["input_id"]
    with seeded_db.begin() as connection:
        connection.execute(text("""
            UPDATE events SET detail=detail-'recovery_status'-'trigger'-'queue_wait_ms'-'detection_ms'
            WHERE action='drafted'
        """))
        connection.execute(text("""
            UPDATE events SET detail=detail-'draft_failed'-'open_check_count'-'trigger'
            WHERE action='daily_note_drafted'
        """))
    result = summary(seeded_db)
    assert result["handed_off"] == 1 and result["recovery_rate"] == 0
    assert result["incidents"][0]["detection_ms"] is None
    assert result["child_recovery"]["targets"] == result["child_recovery"]["recovered"] == 0
    assert result["child_recovery"]["unmeasurable"] == 20
    set_writer(monkeypatch, clean_drafts)
    assert db_client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher).status_code == 202
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE events SET detail=detail-'recovery_status' WHERE action='drafted'"))
    assert summary(seeded_db)["recovered"] == 1
    assert summary(seeded_db)["child_recovery"]["recovered"] == 0


def test_legacy_batch_failure_without_roster_is_unmeasurable_input(
        db_client, teacher, seeded_db, monkeypatch):
    def broken(_payload):
        raise RuntimeError("[TEST] whole batch failed")

    set_writer(monkeypatch, broken)
    input_id = draft(db_client, teacher).json()["input_id"]
    with seeded_db.begin() as connection:
        connection.execute(text("""
            UPDATE events SET detail=detail-'target_child_ids'
            WHERE action='tool_failed' AND detail->>'incident_id'=:id
        """), {"id": str(input_id)})
    children = summary(seeded_db)["child_recovery"]
    assert children["targets"] == 0
    assert children["unmeasurable_inputs"] == 1
    assert children["unmeasurable"] == 0


def test_a_empty_close_and_regenerate_hold_each_version(db_client, teacher, seeded_db, design_a, monkeypatch):
    day = datetime.now(KST).date() - timedelta(days=365)
    assert draft(db_client, teacher, activities=" ", note_date=str(day)).status_code == 422
    body = NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=day, activities="[TEST] 활동", supplies="")
    queued, _ = db_notes.draft(users.get_user(seed.TEACHER), body, BackgroundTasks())
    key = queued["input_id"]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE daily_note_inputs SET activities=NULL WHERE id=:id"), dict(id=key))
    monkeypatch.setattr(runner, "_write", lambda *a, **kw: (_ for _ in ()).throw(AssertionError()))
    runner.run_daily_note_drafts(key)
    path = f"{BASE}/daily-notes/drafts/{key}"
    for version in (1, 2):
        if version == 2:
            assert db_client.post(path + "/regenerate", headers=teacher).json()["kept_edited"] == 0
        status = db_client.get(path, headers=teacher).json()
        assert status["draft_status"] == "failed" and "활동" in status["error"]["message"]
        with seeded_db.connect() as conn:
            assert conn.execute(text("""
                SELECT d.status,h.code,r.kind FROM agent_dispatch d JOIN agent_holds h ON h.dispatch_id=d.id
                JOIN agent_reviews r ON r.dispatch_id=d.id WHERE d.incident_id=:id AND d.input_version=:version
            """), dict(id=key, version=version)).one() == ("held", "H5", "needs_info")
            assert not conn.scalar(text("SELECT count(*) FROM daily_notes WHERE input_id=:id"), dict(id=key))


def test_a_restart_reuses_version_after_switch_off(seeded_db, design_a, monkeypatch):
    user = users.get_user(seed.TEACHER)
    day = datetime.now(KST).date()
    body = NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=day, activities="[TEST] 놀이", supplies="")
    result, _ = db_notes.draft(user, body, BackgroundTasks())
    key = result["input_id"]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE daily_note_inputs SET draft_status='running' WHERE id=:id"), dict(id=key))
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert runner.requeue_daily_note_drafts() == [key]
    runner.run_daily_note_drafts(key)
    runner.run_daily_note_drafts(key)
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT input_version,status,count(*) FROM agent_dispatch WHERE incident_id=:id GROUP BY 1,2
        """), dict(id=key)).all() == [(1, "done", 2)]
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE incident_id=:id"), dict(id=key)) == 20
        assert conn.scalar(text("SELECT count(*) FROM cards WHERE subject_id=:id"), dict(id=key)) == 1
    assert not DayCloseToolbox(user, seed.CLASS_STAR, day, BackgroundTasks()).call("regenerate_drafts")["ok"]


def test_a_regenerate_preserves_edit_and_ready_then_only_teacher_sends(db_client, teacher, seeded_db, design_a):
    key = draft(db_client, teacher, supplies="").json()["input_id"]
    path = f"{BASE}/daily-notes/drafts/{key}/regenerate"
    first, second = notes(db_client, teacher)[:2]
    first["content"]["items"][0]["value"] = "[TEST] 교사가 쓴 문장"
    for note in (first, second):
        assert db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
            "content": note["content"], "confirm": note is second,
            "resolved_checks": [c["id"] for c in note["open_checks"]]}).status_code == 200
    assert db_client.post(path, headers=teacher).json()["kept_edited"] == 1
    listed = {n["id"]: n for n in notes(db_client, teacher)}
    assert listed[first["id"]]["content"] == first["content"] and listed[second["id"]]["status"] == "ready"
    for note in listed.values():
        assert note["status"] != "sent"
        if note["status"] != "ready":
            assert db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
                "confirm": True, "resolved_checks": [c["id"] for c in note["open_checks"]]}).status_code == 200
    assert db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).json()["sent_count"] == 20
    assert db_client.post(path, headers=teacher).status_code == 409
    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    sent = next(n for n in listed.values() if n["child_id"] == str(seed.CHILD))
    reply = db_client.post(f"{BASE}/daily-notes/{sent['id']}/replies", headers=parent, json={"body": "[TEST] 원본 답장"})
    refreshed = next(n for n in notes(db_client, teacher) if n["id"] == sent["id"])
    assert refreshed["replies"][0]["request_id"] == reply.json()["request_id"]
    assert refreshed["replies"][0]["body"] == "[TEST] 원본 답장"
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT status FROM cards WHERE subject_id=:id"), dict(id=key)).one() == ("done",)
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE incident_id=:id"), dict(id=key)) == 40


def test_a_writer_failure_is_held_and_recovered_by_teacher(db_client, teacher, seeded_db, design_a, monkeypatch):
    key = draft(db_client, teacher, activities="[실패]", supplies="").json()["input_id"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT draft_status FROM daily_note_inputs WHERE id=:id"), dict(id=key)) == "failed"
        assert conn.scalar(text("""
            SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:id AND d.status='held'
        """), dict(id=key)) == "H2"
    set_writer(monkeypatch, lambda payload: clean_drafts(dict(payload, activities="[TEST] 복구")))
    assert db_client.post(f"{BASE}/daily-notes/drafts/{key}/regenerate", headers=teacher).status_code == 202
    assert len(notes(db_client, teacher)) == 20 and summary(seeded_db)["recovered"] == 1


def test_a_last_observation_removed_during_write_holds_close(seeded_db, design_a, monkeypatch):
    from app.modules.daily_records.records import erase

    day = datetime.now(KST).date() - timedelta(days=365)
    body = NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=day, activities="[TEST] 활동", supplies="")
    result, _ = db_notes.draft(users.get_user(seed.TEACHER), body, BackgroundTasks())
    key = result["input_id"]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE daily_note_inputs SET activities=' ' WHERE id=:id"), dict(id=key))
        record = conn.scalar(text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,'[TEST] 관찰',:teacher) RETURNING id
        """), dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=day, teacher=seed.TEACHER))

    def write(payload):
        with seeded_db.begin() as conn:
            assert erase(conn, seed.ORG, record) == 1
        return stub_writer.write(payload)

    set_writer(monkeypatch, write)
    runner.run_daily_note_drafts(key)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT draft_status FROM daily_note_inputs WHERE id=:id"), dict(id=key)) == "failed"
        assert conn.scalar(text("SELECT deleted_at IS NOT NULL FROM daily_records WHERE id=:id"), dict(id=record))
        assert conn.scalar(text("SELECT count(*) FROM daily_notes WHERE input_id=:id"), dict(id=key)) == 0
        assert conn.execute(text("""
            SELECT h.code,r.kind FROM agent_holds h JOIN agent_reviews r ON r.dispatch_id=h.dispatch_id
            WHERE r.incident_id=:id
        """), dict(id=key)).one() == ("H5", "needs_info")


def test_job_failure_counts_whole_roster_once(db_client, teacher, seeded_db, monkeypatch):
    def broken(payload):
        raise RuntimeError("[TEST]")

    set_writer(monkeypatch, broken)
    draft(db_client, teacher)
    c = summary(seeded_db)["child_recovery"]
    assert c["targets"] == 20 and c["automatic_targets"] == 20
    assert c["recovered"] == 0 and c["automatic_recovery_rate"] == 0
    assert c["unmeasurable_inputs"] == 0
    ids = [child["child_id"] for child in c["children"]]
    assert len(ids) == len(set(ids))


def test_auto_retry_after_job_failure_recovers_each_child_once(db_client, teacher, seeded_db, monkeypatch):
    def broken(payload):
        raise RuntimeError("[TEST]")

    set_writer(monkeypatch, broken)
    input_id = draft(db_client, teacher).json()["input_id"]
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE daily_note_inputs SET draft_status='queued' WHERE id=:id"), {"id": input_id})
        runner.requeued(connection, input_id, "system")
    set_writer(monkeypatch, clean_drafts)
    runner.run_daily_note_drafts(input_id)
    c = summary(seeded_db)["child_recovery"]
    assert c["targets"] == c["recovered"] == c["automatic_targets"] == 20
    assert c["automatic_recovery_rate"] == 1


def test_later_teacher_regenerate_keeps_automatic_success(db_client, teacher, seeded_db, monkeypatch):
    def broken(payload):
        raise RuntimeError("[TEST]")

    set_writer(monkeypatch, broken)
    input_id = draft(db_client, teacher).json()["input_id"]
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE daily_note_inputs SET draft_status='queued' WHERE id=:id"), {"id": input_id})
        runner.requeued(connection, input_id, "system")
    set_writer(monkeypatch, clean_drafts)
    runner.run_daily_note_drafts(input_id)
    assert db_client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher).status_code == 202
    c = summary(seeded_db)["child_recovery"]
    assert c["automatic_targets"] == 20
    assert c["automatic_recovery_rate"] == 1
    assert c["teacher_regenerate"] == 0


def test_requeue_is_pending_then_failure_is_handed_off(db_client, teacher, seeded_db, monkeypatch):
    def broken(payload):
        raise RuntimeError("[TEST]")

    set_writer(monkeypatch, broken)
    input_id = draft(db_client, teacher).json()["input_id"]
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE daily_note_inputs SET draft_status='queued' WHERE id=:id"), {"id": input_id})
        runner.requeued(connection, input_id, "system")
    c = summary(seeded_db)["child_recovery"]
    assert c["pending"] == 20
    assert c["handed_off"] == 0
    assert c["automatic_recovery_rate"] == 0

    runner.run_daily_note_drafts(input_id)
    c = summary(seeded_db)["child_recovery"]
    assert c["pending"] == 0
    assert c["handed_off"] == 20


def test_partial_history_keeps_unmeasurable_input(db_client, teacher, seeded_db, monkeypatch):
    def broken(payload):
        raise RuntimeError("[TEST]")

    set_writer(monkeypatch, broken)
    input_id = draft(db_client, teacher).json()["input_id"]
    with seeded_db.begin() as connection:
        connection.execute(text("""
            UPDATE events SET detail=detail-'target_child_ids'
            WHERE action='tool_failed' AND detail->>'incident_id'=:id
        """), {"id": str(input_id)})
    set_writer(monkeypatch, all_templates)
    assert db_client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher).status_code == 202
    c = summary(seeded_db)["child_recovery"]
    assert c["targets"] == 20
    assert c["unmeasurable_inputs"] == 1


def _queued_input(note_date=None):
    day = note_date or datetime.now(KST).date()
    body = NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=day, activities="[TEST] 활동", supplies="")
    result, _ = db_notes.draft(users.get_user(seed.TEACHER), body, BackgroundTasks())
    return result["input_id"]


def test_queue_failure_counts_whole_roster(seeded_db):
    input_id = _queued_input()
    runner.queue_failed(input_id)
    c = summary(seeded_db)["child_recovery"]
    assert c["targets"] == 20
    assert c["handed_off"] == 20
    assert c["unmeasurable_inputs"] == 0


def test_stalled_requeue_is_pending_then_recovered(seeded_db, monkeypatch):
    input_id = _queued_input()
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE daily_note_inputs SET draft_status='running' WHERE id=:id"), {"id": input_id})
    assert [str(value) for value in runner.requeue_daily_note_drafts()] == [str(input_id)]
    c = summary(seeded_db)["child_recovery"]
    assert c["pending"] == 20
    assert c["automatic_recovery_rate"] == 0
    set_writer(monkeypatch, clean_drafts)
    runner.run_daily_note_drafts(input_id)
    c = summary(seeded_db)["child_recovery"]
    assert c["recovered"] == 20
    assert c["automatic_recovery_rate"] == 1


def test_retry_exhausted_is_handed_off_once(seeded_db):
    input_id = _queued_input()
    for _ in range(3):
        with seeded_db.begin() as connection:
            connection.execute(text("UPDATE daily_note_inputs SET draft_status='running' WHERE id=:id"), {"id": input_id})
        runner.requeue_daily_note_drafts()
    c = summary(seeded_db)["child_recovery"]
    assert c["targets"] == 20
    assert c["handed_off"] == 20
    assert c["pending"] == 0


def test_batch_and_child_failure_count_once(db_client, teacher, seeded_db, monkeypatch):
    def broken(payload):
        raise RuntimeError("[TEST]")

    set_writer(monkeypatch, broken)
    input_id = draft(db_client, teacher).json()["input_id"]
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE daily_note_inputs SET draft_status='queued' WHERE id=:id"), {"id": input_id})
        runner.requeued(connection, input_id, "system")
    set_writer(monkeypatch, all_templates)
    runner.run_daily_note_drafts(input_id)
    c = summary(seeded_db)["child_recovery"]
    assert c["targets"] == 20
    assert c["recovered"] == 0
    ids = [child["child_id"] for child in c["children"]]
    assert len(ids) == len(set(ids))


def test_two_batches_are_counted_separately(db_client, teacher, seeded_db, monkeypatch):
    def broken(payload):
        raise RuntimeError("[TEST]")

    set_writer(monkeypatch, broken)
    first = draft(db_client, teacher).json()["input_id"]
    second = _queued_input(datetime.now(KST).date() - timedelta(days=1))
    runner.queue_failed(second)
    c = summary(seeded_db)["child_recovery"]
    assert c["targets"] == 40
    per_input = Counter(child["input_id"] for child in c["children"])
    assert per_input == {str(first): 20, str(second): 20}


def test_recovery_events_keep_ids_only_and_skip_protected(db_client, teacher, seeded_db, monkeypatch):
    set_writer(monkeypatch, clean_drafts)
    input_id = draft(db_client, teacher).json()["input_id"]
    target = notes(db_client, teacher)[0]
    assert db_client.patch(f"{BASE}/daily-notes/{target['id']}", headers=teacher, json={
        "content": target["content"], "confirm": True,
        "resolved_checks": [check["id"] for check in target["open_checks"]],
    }).status_code == 200
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE daily_note_inputs SET draft_status='running' WHERE id=:id"), {"id": input_id})
    assert [str(value) for value in runner.requeue_daily_note_drafts()] == [str(input_id)]
    rows = history(seeded_db, input_id)
    detail = rows[-1]["detail"]
    assert len(detail["target_child_ids"]) == 19
    assert target["child_id"] not in detail["target_child_ids"]
    with seeded_db.connect() as connection:
        names = connection.execute(text("SELECT display_name FROM children WHERE classroom_id=:id"),
                                   {"id": seed.CLASS_STAR}).scalars().all()
    serialized = str([row["detail"] for row in rows])
    assert all(name not in serialized for name in names)
