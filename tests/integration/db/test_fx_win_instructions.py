"""[TEST] 요청 유형도 업무도 지정하지 않은 교직원 지시."""

from dataclasses import replace
from datetime import datetime, timedelta
import json

import pytest
from sqlalchemy import text

from agents import llm
from app.core import config, users
from app.core.schedule import KST, working_day
from app.mock import seed
from app.modules.consultations import preparation
from tests.integration.db.test_cards import BASE, auth

URL = BASE + "/staff/instructions"


@pytest.fixture
def instruction(db_client, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "test")
    monkeypatch.setenv("ANSWER_GATHER", "fixed")
    calls = []

    def send(jobs, *, proposal=None, **changes):
        def model(self, system, user):
            calls.append((self.role, system, json.loads(user)))
            if self.role == "SUPERVISOR":
                return dict(jobs=jobs, **(proposal or {}))
            if self.role == "DOCUMENT":
                return {"summary": "[TEST] 상담 요약", "parent_concerns": [], "agreed_actions": [],
                        "sensitive_mentions": [], "follow_up_date": None}
            return {}
        monkeypatch.setattr(llm.OpenAIModel, "json", model)
        payload = dict(body="[TEST] 회의 자료용 귀가 규정은? 010-1234-5678", classroom_id=str(seed.CLASS_STAR))
        return db_client.post(URL, headers=auth(seed.TEACHER), json=payload | changes)
    return send, calls


def assigned(engine, source):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT d.work_type,d.role,r.kind FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id
            WHERE d.source_id=:source ORDER BY d.seq
        """), dict(source=source)).all()


def test_free_question(instruction, seeded_db):
    send, calls = instruction
    response = send(["inquiry", "inquiry"])
    assert response.status_code == 200, response.text
    assert assigned(seeded_db, response.json()["source_id"]) == [("inquiry", "reply", "reply_draft")]
    assert calls[0][0] == "SUPERVISOR" and "010-1234-5678" not in str(calls)
    assert "pickup" not in calls[0][2]["jobs_available"]


def test_pasted_consultation_transcript_gets_database_situation_card(instruction, monkeypatch):
    send, calls = instruction
    monkeypatch.setattr(config, "settings", replace(config.settings, consultation_analyzer="openai"))
    response = send(["consult_summary"], work_type="consult_summary", child_id=str(seed.CHILD),
                    transcript="[TEST] 보호자: 다음 주 상담해 주세요")
    assert response.status_code == 200, response.text
    summary = next(call for call in calls if call[0] == "DOCUMENT")
    system = summary[1]
    assert "## 지금 상황" in system
    assert "- 오늘:" in system and "- 상담한 날:" in system
    assert "- 이 요청의 아이: 하늘" in system
    assert "- 이 아이의 반: 만 4세 별빛반" in system
    assert "- 이 아이의 나이: 만 4세" in system


def test_schedule_and_memo(instruction, seeded_db, db_client):
    send, _ = instruction
    today = datetime.now(KST).date()
    day = next(today + timedelta(days=n) for n in range(4, 15) if working_day(today + timedelta(days=n)))
    with seeded_db.connect() as conn:
        before = tuple(conn.scalar(text(f"SELECT count(*) FROM {t}"))
                       for t in ("requests", "consultation_slots", "consultation_bookings"))
    response = send(["consultation", "consult_prep"], child_id=str(seed.CHILD),
                    body=f"[TEST] {day} 상담 빈 시간과 오늘 관찰을 준비해 주세요")
    assert response.status_code == 200, response.text
    key = response.json()["source_id"]
    assert assigned(seeded_db, key) == [
        ("consultation", "schedule", "consult_slots"), ("consult_prep", "schedule", "director_report")]
    with seeded_db.connect() as conn:
        assert before == tuple(conn.scalar(text(f"SELECT count(*) FROM {t}"))
                               for t in ("requests", "consultation_slots", "consultation_bookings"))
        with pytest.raises(PermissionError):
            preparation.enqueue(conn, seed.ORG, key)
        with pytest.raises(PermissionError):
            preparation.private_memo(conn, seed.ORG, users.get_user(seed.DIRECTOR), key)

    def reviews(actor):
        rows = db_client.get(BASE + "/staff/reviews", headers=auth(actor)).json()["items"]
        return {r["kind"]: r["reason"] for r in rows if r["target"]["source_id"] == key}
    got = reviews(seed.TEACHER)
    assert f"{day.month}월 {day.day}일" in got["consult_slots"] and "관찰" in got["director_report"]  # 화면과 같은 날짜 꼴
    assert "director_report" not in reviews(seed.DIRECTOR)
    assert not reviews(seed.TEACHER_OTHER)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET classroom_id=:new WHERE id=:child"),
                     dict(new=seed.CLASS_SUN, child=seed.CHILD))
    assert "director_report" not in reviews(seed.TEACHER)


def test_unauthorized_or_urgent_assignment(instruction, seeded_db):
    send, calls = instruction
    for jobs in [["pickup"], ["consult_prep"], ["inquiry", "medication"], []]:
        assert send(jobs).status_code == 503
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch"))
    calls.clear()
    response = send(["inquiry"], proposal=dict(risk_level="urgent"))
    assert assigned(seeded_db, response.json()["source_id"]) == [("inquiry", "reply", "director_report")]
    assert [role for role, *_ in calls] == ["SUPERVISOR"]
    calls.clear()
    urgent = send(["inquiry"], body="[TEST] 아이가 다쳤어요")
    assert assigned(seeded_db, urgent.json()["source_id"]) == [("inquiry", "reply", "director_report")]
    assert [role for role, *_ in calls] == ["SUPERVISOR"] * 2  # 다친 말이면 한 번 다시 묻고, 답을 못 받으면 원장이 본다


@pytest.mark.parametrize("deleted", [False, True])
def test_record_citation_checked_again_at_save(instruction, db_client, seeded_db, monkeypatch, deleted):
    monkeypatch.setenv("ANSWER_GATHER", "agent")
    day = datetime.now(KST).date()
    with seeded_db.begin() as conn:
        record = conn.scalar(text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,'[TEST] 달팽이를 빚었어요',:author) RETURNING id
        """), dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=day, author=seed.TEACHER))

    def model(self, system, user):
        if self.role == "SUPERVISOR":
            return dict(jobs=["inquiry"])
        if self.role == "GATHER":
            return dict(calls=[dict(tool="child_records", args=dict(date=str(day)))], done=True)
        if self.role == "DOCUMENT":
            return dict(text="달팽이를 빚었어요", evidence=[dict(source="daily_record", record_id=str(record),
                                                         chunk_id=None, quote="달팽이를 빚었어요")])
        if deleted:
            with seeded_db.begin() as conn:
                conn.execute(text("UPDATE daily_records SET deleted_at=now() WHERE id=:id"), dict(id=record))
        return dict(passed=True, issues=[])

    monkeypatch.setattr(llm.OpenAIModel, "json", model)
    response = db_client.post(URL, headers=auth(seed.TEACHER), json=dict(
        body="[TEST] 오늘 점토로 뭘 빚었나요?", classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD)))
    with seeded_db.connect() as conn:
        row = conn.execute(text("""
            SELECT r.payload,h.code FROM agent_reviews r LEFT JOIN agent_holds h USING(dispatch_id)
            WHERE r.incident_id=:id
        """), dict(id=response.json()["source_id"])).one()
    if deleted:
        assert row.code == "H3" and not row.payload
    else:
        assert row.code is None and row.payload == dict(text="달팽이를 빚었어요", evidence_ids=[str(record)])


def test_no_partial_review_on_save_error(instruction, seeded_db, monkeypatch):
    from app.modules.cards import commands

    save, seen = commands.save_review, []

    def fail_second(*args, **kwargs):
        seen.append(save(*args, **kwargs))
        if len(seen) == 2:
            raise RuntimeError("[TEST] 저장 실패")
        return seen[-1]

    monkeypatch.setattr(commands, "save_review", fail_second)
    send, _ = instruction
    assert send(["inquiry", "consult_prep"], child_id=str(seed.CHILD)).status_code == 500
    assert len(seen) == 2
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch"))
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews"))


def test_missing_supervisor_does_not_guess_between_jobs(instruction, seeded_db, monkeypatch):
    send, calls = instruction
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert send([], child_id=str(seed.CHILD)).status_code == 503
    assert not calls
    response = send([])
    assert assigned(seeded_db, response.json()["source_id"]) == [("inquiry", "reply", "reply_draft")]
