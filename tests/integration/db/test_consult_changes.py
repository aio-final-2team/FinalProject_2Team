"""[TEST] 상담 준비가 지난 알림장을 학기 처음부터 읽고, 달라진 것을 근거 날짜와 함께 담임에게만 줘요."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents import consultations
from app.core import config
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import preparation
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.db.test_a_schedule import booked as booked, run
from tests.integration.db.test_cards import BASE, auth

NOW = datetime.now(KST)
START = NOW.date() - timedelta(days=60)  # 개학 첫 주에 돌려도 같게, 학기 첫날을 60일 전으로 두고 봐요
DAYS = [START + timedelta(days=n) for n in range(6)]


def sent_notes(engine, texts, *, days=DAYS, child=seed.CHILD, status="sent"):
    with engine.begin() as conn:
        for day, line in zip(days, texts, strict=False):
            entry = conn.scalar(text("""INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,activities,supplies,
                draft_status,author_id) VALUES (:org,:room,:day,'[TEST] 반 전체 활동','없음','succeeded',:teacher)
                ON CONFLICT (classroom_id,note_date) DO UPDATE SET supplies='없음' RETURNING id"""),
                dict(org=seed.ORG, room=seed.CLASS_STAR, day=day, teacher=seed.TEACHER))
            items = [dict(key="day", label="오늘 하루", value="[TEST] 반 전체 활동"), dict(key="child", label="아이 메모", value=line)]
            conn.execute(text("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,content,ai_original,
                confirmed_by,confirmed_at,sent_at) VALUES (:org,:input,:child,:day,:status,CAST(:content AS jsonb),'{}',
                :teacher,now(),now())"""), dict(org=seed.ORG, input=entry, child=child, day=day, status=status,
                teacher=seed.TEACHER, content=json.dumps(dict(items=items))))


@pytest.fixture
def ai(monkeypatch):
    """바깥 AI 대신 정해 둔 답을 주고, 받은 줄을 모아요."""
    fake = SimpleNamespace(calls=[], answer=dict(changes=[]))

    def ask(site, system, data, about, **_):
        fake.calls.append((data, about))
        if isinstance(fake.answer, Exception):
            raise fake.answer
        return fake.answer

    monkeypatch.setattr(consultations, "ask", ask)
    monkeypatch.setattr(preparation, "semester_start", lambda day: START)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    return fake


def instruct(client):
    response = client.post(f"{BASE}/staff/instructions", headers=auth(seed.TEACHER), json=dict(
        work_type="consult_prep", classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD),
        body="[TEST] 상담을 준비해 주세요", client_request_id=str(uuid4())))
    assert response.status_code == 200, response.text
    return response.json()["source_id"]


def opened(client, key, actor=seed.TEACHER):
    return client.get(f"{BASE}/staff/instructions/{key}/preparation", headers=auth(actor))


@pytest.mark.parametrize("day,start", [("2026-12-30", "2026-09-01"), ("2027-02-10", "2026-09-01"),
                                       ("2027-03-01", "2027-03-01"), ("2027-08-31", "2027-03-01"), ("2026-09-01", "2026-09-01")])
def test_semester_start(day, start):
    assert preparation.semester_start(date.fromisoformat(day)) == date.fromisoformat(start)


def test_story_covers_semester_and_is_asked_once_until_notes_change(db_client, seeded_db, ai):
    sent_notes(seeded_db, ["지난 학기 글"], days=[START - timedelta(days=1)])
    sent_notes(seeded_db, ["아직 안 보낸 글"], days=[DAYS[5]], status="ready")
    sent_notes(seeded_db, ["노을이와 줄에 걸렸어요.", "줄을 한 번 넘었어요.", "그림을 그렸어요."])
    first, second, third = map(str, DAYS[:3])
    ai.answer = dict(changes=[dict(text="줄에 걸리다가 한 번 넘었어요.", dates=[second, first]),
                              dict(text="없는 날을 댄 말", dates=[first, str(DAYS[4])]),
                              dict(text="하루뿐인 말", dates=[third, third])])
    key = instruct(db_client)
    first_look = db_client.get(f"{BASE}/staff/instructions/{key}/preparation?find=false", headers=auth(seed.TEACHER)).json()
    assert len(first_look["notes"]) == 3 and first_look["changes"] is None and not ai.calls
    memo = opened(db_client, key).json()
    assert [n["date"] for n in memo["notes"]] == [first, second, third]
    assert memo["notes"][0]["text"] == "○○이와 줄에 걸렸어요."  # 반 전체 활동은 빼고, 다른 아이 이름은 가려요
    assert memo["changes"] == [dict(text="줄에 걸리다가 한 번 넘었어요.", dates=[first, second])]
    assert opened(db_client, key).json() == memo and len(ai.calls) == 1
    data, about = ai.calls[0]
    assert data["lines"] == memo["notes"] and about.names == ("하늘",)
    with seeded_db.begin() as conn:
        assert "그림을 그렸어요" not in str(conn.execute(text("SELECT payload FROM agent_reviews")).all())
        conn.execute(text("UPDATE daily_notes SET content=replace(content::text,'그림을 그렸어요','고친 글이에요')::jsonb"))
    assert opened(db_client, key).json()["notes"][2]["text"] == "고친 글이에요." and len(ai.calls) == 2


def test_failure_shows_only_notes_and_tries_again(db_client, seeded_db, ai):
    sent_notes(seeded_db, ["하나", "둘"])
    key = instruct(db_client)
    for answer in (RuntimeError("[TEST]"), dict(changes=[dict(text="근거 없음", dates=[])]), dict(changes="[TEST] 모양 오류")):
        ai.answer = answer
        memo = opened(db_client, key).json()
        assert memo["changes"] is None and len(memo["notes"]) == 2
    ai.answer = dict(changes=[])
    assert opened(db_client, key).json()["changes"] == [] and len(ai.calls) == 4
    assert opened(db_client, key).json()["changes"] == [] and len(ai.calls) == 4


def test_only_this_teacher_and_nothing_leaves_the_private_screen(db_client, seeded_db, ai):
    sent_notes(seeded_db, ["하나", "둘"])
    ai.answer = dict(changes=[dict(text="[TEST] 담임만 볼 말", dates=[str(d) for d in DAYS[:2]])])
    key = instruct(db_client)
    assert opened(db_client, key).json()["changes"]
    for actor in (seed.DIRECTOR, seed.PARENT, seed.TEACHER_OTHER):
        assert opened(db_client, key, actor).status_code in (403, 404)
    for actor in (seed.DIRECTOR, seed.TEACHER, seed.TEACHER_OTHER):
        assert "담임만 볼 말" not in db_client.get(f"{BASE}/staff/reviews", headers=auth(actor)).text


@pytest.mark.parametrize("ago,kept", [(10, ["하나", "둘", "셋"]), (None, ["하나", "둘", "셋"]), (40, ["셋"])])
def test_booking_preparation_starts_after_the_last_held_consultation(db_client, seeded_db, booked, ai, ago, kept):
    bid, _ = booked
    held = NOW - timedelta(days=ago or 40)
    # 지난 상담이 40일 전이면 그날까지의 글은 빼고, 한 달 안이거나 취소한 상담이면 처음부터 읽어요.
    days = [held.date() - timedelta(days=1), held.date(), held.date() + timedelta(days=1)]
    booking(SimpleNamespace(engine=seeded_db), held, status="done" if ago else "cancelled")
    sent_notes(seeded_db, ["하나", "둘", "셋"], days=days)
    assert opened(db_client, bid).status_code == 404  # 아직 준비를 만들지 않았어요
    run(seeded_db, "consult_prep", bid)
    memo = opened(db_client, bid)
    assert memo.status_code == 200 and [n["text"] for n in memo.json()["notes"]] == kept
