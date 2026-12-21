"""[TEST] 알림장 카드의 legacy 결과와 호출자 트랜잭션을 보존한다."""

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

from fastapi import BackgroundTasks
from sqlalchemy import text
from app.core.pii_fields import event_query
from app.core.pii_fields import pii_json, patch_json

from app.api.schemas.actions import NoteDraftIn
from app.core import config, users
from app.core.schedule import KST, due_at
from app.mock import seed
from app.modules.cards import commands
from app.modules.daily_notes import notes, runner, stub_writer


def card(conn, key):
    return dict(conn.execute(pii_json("SELECT * FROM cards WHERE subject_id=:id", reads=('cards.draft', 'cards.check_result')), {"id": key}).mappings().one())


def unchanged_fields(before, after):
    assert {k: v for k, v in after.items() if k != "draft"} == {
        k: v for k, v in before.items() if k != "draft"}


def test_legacy_lifecycle_keeps_card_and_history_after_design_switch(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    dispatched = []
    monkeypatch.setattr(notes, "dispatch", lambda *args: dispatched.append(args[:2]))
    monkeypatch.setattr(runner, "_write", lambda payload, token, **kw: stub_writer.write(payload))
    teacher = users.get_user(seed.TEACHER)
    body = NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=datetime.now(KST).date(),
                       activities="[TEST] 블록 놀이", supplies="")
    started = datetime.now(KST)
    result, created = notes.draft(teacher, body, BackgroundTasks())
    key = result["input_id"]
    assert created and result == {"input_id": key, "draft_status": "queued", "error": None}
    with seeded_db.begin() as conn:
        initial = card(conn, key)
        assert initial["draft"] == {"summary": "반 알림장 확인"}
        assert (initial["kind"], initial["status"], initial["assignee_id"], initial["version"]) == (
            "daily_note", "pending", seed.TEACHER, 1)
        assert due_at(started, kind="daily_note") <= initial["due_at"] <= due_at(datetime.now(KST), kind="daily_note")
        assert conn.scalar(text("SELECT count(*) FROM events WHERE card_id=:id"), {"id": initial["id"]}) == 0
        patch_json(conn, 'cards.draft', 'id=:id', {"id": initial["id"]}, {"keep": {"token": 1}})
        conn.execute(text("UPDATE cards SET version=7 WHERE id=:id"), {"id": initial["id"]})
        initial = card(conn, key)
    assert notes.draft(teacher, body, BackgroundTasks()) == (result, False)
    assert dispatched == [("daily_note", key)]

    # 설정을 바꿔도 legacy로 시작한 입력은 같은 경로로 끝낸다.
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    with seeded_db.begin() as conn:
        before_retry = conn.scalar(text("SELECT clock_timestamp()"))
        runner.requeued(conn, key, "system")
        retried = card(conn, key)
        unchanged_fields(initial, retried)
        assert retried["draft"]["draft_trigger"] == "auto_retry"
        assert before_retry <= datetime.fromisoformat(retried["draft"]["draft_queued_at"]) <= conn.scalar(
            text("SELECT clock_timestamp()"))
    runner.run_daily_note_drafts(key)
    with seeded_db.connect() as conn:
        written = card(conn, key)
        unchanged_fields(initial, written)
        assert written["draft"]["validation_result"] == "all_children_passed"
        assert written["draft"]["queue_wait_ms"] >= 0
        assert datetime.fromisoformat(written["draft"]["draft_started_at"]) >= before_retry
    regenerated = notes.regenerate(teacher, key, BackgroundTasks())
    assert regenerated == {**result, "kept_edited": 0}
    with seeded_db.connect() as conn:
        waiting = card(conn, key)
        unchanged_fields(initial, waiting)
        assert waiting["draft"]["draft_trigger"] == "teacher_regenerate"
        assert waiting["draft"]["regenerated_by"] == str(teacher.id)
        assert waiting["draft"]["keep"] == {"token": 1}
    runner.run_daily_note_drafts(key)
    with seeded_db.connect() as conn:
        final = card(conn, key)
        unchanged_fields(initial, final)
        assert final["draft"]["keep"] == {"token": 1}
        assert final["draft"]["regenerated_by"] == str(teacher.id)
        assert final["draft"]["validation_result"] == "all_children_passed"
        history = conn.execute(event_query("SELECT action,actor_type,actor_id,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE card_id=:id ORDER BY id"),
                               {"id": initial["id"]}).mappings().all()
        assert [(r["action"], r["actor_type"], r["actor_id"]) for r in history] == [
            ("agent_requeued", "system", None), ("drafted", "agent", None),
            ("agent_requeued", "user", teacher.id), ("drafted", "agent", None)]
        assert [r["detail"]["retry_count"] for r in history] == [1, 1, 1, 1]
        assert [r["detail"]["trigger"] for r in history] == [
            "auto_retry", "auto_retry", "teacher_regenerate", "teacher_regenerate"]
        assert conn.scalar(text("SELECT draft_status FROM daily_note_inputs WHERE id=:id"), {"id": key}) == "succeeded"
        assert conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE source_id=:id"), {"id": str(key)}) == 0
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE card_id=:id"), {"id": initial["id"]}) == 0
    assert dispatched == [("daily_note", key), ("daily_note", key)]


def test_owner_commands_leave_commit_and_queue_clock_to_caller(seeded_db):
    key, due = uuid4(), due_at(datetime.now(KST), kind="daily_note")
    with seeded_db.connect() as conn, conn.begin():
        with conn.begin_nested() as savepoint:
            commands.create_legacy_note_batch(conn, seed.ORG, key, seed.TEACHER, due)
            initial = card(conn, key)
            commands.requeue_legacy_note_batch(conn, key, "auto_retry")
            commands.merge_legacy_note_batch(conn, key, {"keep": {"token": 1}}, org_id=seed.ORG)
            # 첫 생성 시각을 쓰는 경우와 과거·미래 큐 시각의 대기시간을 검증한다.
            for offset in (None, -2, 2):
                queued = datetime.now(KST) - timedelta(seconds=3)
                draft = card(conn, key)["draft"]
                draft.pop("draft_queued_at", None)
                conn.execute(pii_json("UPDATE cards SET draft=CAST(:draft AS jsonb) WHERE subject_id=:id",
                                      writes={"draft": "cards.draft"}), {"id": key, "draft": draft})
                if offset is not None:
                    commands.merge_legacy_note_batch(conn, key, {
                        "draft_queued_at": (datetime.now(KST) + timedelta(seconds=offset)).isoformat()})
                effective = datetime.fromisoformat(card(conn, key)["draft"]["draft_queued_at"]) if offset else queued
                before = conn.scalar(text("SELECT clock_timestamp()"))
                metadata = commands.start_legacy_note_batch(conn, seed.ORG, key, queued)
                after = conn.scalar(text("SELECT clock_timestamp()"))
                assert max(0, round((before - effective).total_seconds() * 1000) - 1) <= metadata["queue_wait_ms"]
                assert metadata["queue_wait_ms"] <= max(0, round((after - effective).total_seconds() * 1000) + 1)
                assert metadata["keep"] == {"token": 1}
            commands.merge_legacy_note_batch(conn, key, {"validation_result": "some_children_template"})
            final = card(conn, key)
            unchanged_fields(initial, final)
            assert final["draft"]["validation_result"] == "some_children_template"
            commands.merge_legacy_note_batch(conn, key, {"keep": "[TEST] 다른 원"}, org_id=uuid4())
            assert card(conn, key) == final
            with seeded_db.connect() as observer:
                assert observer.scalar(text("SELECT count(*) FROM cards WHERE subject_id=:id"), {"id": key}) == 0
            savepoint.rollback()
        assert conn.scalar(text("SELECT count(*) FROM cards WHERE subject_id=:id"), {"id": key}) == 0
