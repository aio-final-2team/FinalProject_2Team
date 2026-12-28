"""[TEST] 스케줄의 원문 대조, 정정 중복 방지와 담임 전용 기록."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid5

import pytest
from sqlalchemy import text

from agents import consultations as analysis
from agents.guardrails.sensitive import mask_sensitive
from agents.graphs.dispatch import dispatch
from agents.graphs.role_tools import Toolbox
from app.api.schemas.consultation_notes import ConsultationNoteEdit
from app.core import config, consultation_notes as core, jobs, media, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.consultations import notes, preparation
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Claim, Incident, Scope, WorkItem, final_check
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.db.test_a_dispatch_store import deadline
from tests.integration.db.test_a_sources import EVENT, ORG, ROOM, TODAY, upload

STAFF = Scope(ORG, ROOM, seed.DIRECTOR, TODAY)
TEACHER = Scope(ORG, ROOM, seed.TEACHER, TODAY, seed.TEACHER, seed.CHILD)












@pytest.fixture
def booked(seeded_db, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(core, "settings", replace(core.settings, consultation_analyzer="stub"))
    monkeypatch.setattr(core, "_repo", lambda: notes)
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    bid, _ = booking(SimpleNamespace(engine=seeded_db), datetime.now(KST))
    return bid, users.get_user(seed.TEACHER)


def run(engine, kind, source):
    event = Incident(ORG, source, kind, source, 1, None, TEACHER, str(source))
    with engine.begin() as conn:
        root = store.enqueue(conn, ORG, event)
        until = deadline(conn)
        claim = store.claim(conn, ORG, root, until)
    ports = SimpleNamespace(transaction=engine.begin, store=store, cards=cards, schedule=preparation, final_check=final_check)
    result, = dispatch(event, ports, claim, lease_until=until, parallel=False)
    assert result.cards and not result.reports and not result.holds
    with engine.begin() as conn:
        assert store.claim(conn, ORG, root, until) is None
        return conn.execute(text("SELECT * FROM agent_reviews WHERE incident_id=:id"), dict(id=source)).mappings().one()


def test_private_preparation_only_for_booking_teacher(seeded_db, booked):
    bid, teacher = booked
    with seeded_db.begin() as conn:
        conn.execute(text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,'[TEST] 비공개 관찰',:author)
        """), dict(org=ORG, room=ROOM, child=seed.CHILD, day=TODAY, author=teacher.id))
        assert preparation.enqueue(conn, ORG, bid) == preparation.enqueue(conn, ORG, bid)
        assert preparation.private_memo(conn, ORG, teacher, bid)["observations"] == ["[TEST] 비공개 관찰"]
        for user in (seed.DIRECTOR, seed.TEACHER_OTHER):
            with pytest.raises(PermissionError):
                preparation.private_memo(conn, ORG, users.get_user(user), bid)
    review = run(seeded_db, "consult_prep", bid)
    assert review["assignee_id"] == teacher.id and review["kind"] == "director_report"
    assert review["payload"] == {"summary": "상담 준비 · 이전 확정 기록 0건 · 오늘 관찰 1건"}


def test_cancelled_booking_cannot_prepare(seeded_db, booked):
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE consultation_bookings SET status='cancelled'"))
        with pytest.raises(PermissionError):
            preparation.enqueue(conn, ORG, booked[0])


@pytest.fixture
def recorded(booked):
    bid, teacher = booked
    note = core.upload(teacher, bid, (analysis.FIXTURES / "consult-01.mp3").read_bytes(), True)
    return Incident(ORG, note["id"], "consult_summary", note["id"], 1, None, TEACHER, "[TEST]")


def test_legacy_revoked_guardian_consent_stops_analysis_before_models(seeded_db, booked, monkeypatch):
    bid, teacher = booked
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    note = core.upload(teacher, bid, (analysis.FIXTURES / "consult-01.mp3").read_bytes(), True)
    calls = []
    monkeypatch.setattr(analysis, "transcribe", lambda *args, **kwargs: calls.append("transcribe"))
    monkeypatch.setattr(analysis, "summarize", lambda *args, **kwargs: calls.append("summarize"))
    with seeded_db.begin() as conn:
        conn.execute(text("""DELETE FROM user_consents c USING consultation_bookings b, requests r
            WHERE b.id=:id AND r.id=b.request_id AND c.user_id=r.requester_id AND c.item='ai_processing'"""), dict(id=bid))
    core.run(note["id"])
    assert calls == []
    detail = core.detail(teacher, bid)
    assert (detail["status"], detail["failure_reason"]) == ("failed", "보호자가 AI 처리에 동의해야 상담 녹음을 올릴 수 있어요.")


def test_only_recording_to_draft_then_human_confirmation(seeded_db, booked, recorded, monkeypatch):
    bid, teacher = booked
    key = recorded.source_id
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    core.run(key)
    assert core.detail(teacher, bid)["status"] == "pending"
    original = analysis.summarize
    transcripts = []

    def capture(transcript, **options):
        transcripts.append(transcript)
        return original(transcript, **options)

    monkeypatch.setattr(analysis, "summarize", capture)
    review = run(seeded_db, "consult_summary", key)
    script = analysis.registered((analysis.FIXTURES / "consult-01.mp3").read_bytes())
    assert transcripts == [mask_sensitive("\n".join(f"{role}: {line}" for role, line in script["lines"]))]
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM events WHERE detail ? 'transcript'"))
    assert review["consultation_note_id"] == key and review["payload"] == {} and review["card_id"] is None
    note = core.detail(teacher, bid)
    assert note["status"] == "draft" and not note["confirmed_at"]
    assert note["ai_original"]["transcript"] == transcripts[0]
    with notes.edit(teacher, bid) as box:
        path = media.path(box["note"]["audio_path"])
    assert path.exists()
    body = ConsultationNoteEdit(content=note["content"], confirm=True)
    assert core.update(teacher, bid, body)["confirmed_by"] == teacher.id and not path.exists()


def test_second_recording_continues_after_supervised_summary(seeded_db, booked, recorded, monkeypatch):
    """[TEST] 감독이 앞부분을 끝낸 기록에도 이어 녹음한 뒷부분이 붙고, 검토는 하나 그대로예요."""
    bid, teacher = booked
    key = recorded.source_id
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, data_backend="db"))
    run(seeded_db, "consult_summary", key)
    front = core.detail(teacher, bid)
    assert front["status"] == "draft"
    assert core.upload(teacher, bid, (analysis.FIXTURES / "consult-02.mp3").read_bytes())["id"] == key
    jobs.run_consultation_note(key)
    note = core.detail(teacher, bid)
    assert note["status"] == "draft" and note["ai_original"]["transcript"].startswith(front["ai_original"]["transcript"] + "\n")
    assert note["content"] != front["content"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE consultation_note_id=:id"), dict(id=key)) == 1
        assert conn.scalar(text("SELECT count(*) FROM events WHERE action='consultation_note_uploaded'")) == 2


def test_wrong_actor_cannot_summarize(recorded):
    for actor in (seed.TEACHER_OTHER, seed.DIRECTOR, seed.PARENT):
        with pytest.raises((PermissionError, ValueError)):
            preparation.summarize_consultation(replace(recorded, scope=replace(TEACHER, actor_id=actor, teacher_id=actor)),
                                               WorkItem(1, "consult_summary"))


def test_expired_recording_is_refused_before_and_after_cleanup(seeded_db, recorded):
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE consultation_notes SET created_at=now()-interval '8 days'"))
    for phase in range(2):
        with pytest.raises(ValueError):
            preparation.summarize_consultation(recorded, WorkItem(1, "consult_summary"))
        if not phase:
            assert core.expire_unconfirmed() == 1


def test_late_summary_cannot_recreate_expired_note(seeded_db, booked, recorded, monkeypatch):
    analyze = core.analyze

    def expire_during_analysis(*args, **kwargs):
        result = analyze(*args, **kwargs)
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE consultation_notes SET created_at=now()-interval '8 days'"))
        assert core.expire_unconfirmed() == 1
        return result

    monkeypatch.setattr(core, "analyze", expire_during_analysis)
    with pytest.raises(ValueError):
        preparation.summarize_consultation(recorded, WorkItem(1, "consult_summary"))
    with notes.edit(booked[1], booked[0]) as box:
        assert box["note"] is None
