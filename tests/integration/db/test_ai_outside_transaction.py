"""[TEST] AI를 기다리는 동안 DB 연결을 쥐지 않고, 그 사이 바뀐 것은 저장할 때 다시 봐요."""


from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core import db, missed as missed_rules, online_judge as judge, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import slots
from app.modules.daily_notes import care_service
from app.modules.feed import missed
from app.modules.requests import commands, requests
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_consultations import book, choose
from tests.integration.db.test_a_reply import run
from tests.integration.db.test_a_sources import ORG
from tests.integration.db.test_care_read import agent as agent
from tests.integration.db.test_consultations import auth
from tests.integration.db.test_fx_fail_preferred import future, label
from tests.integration.db.test_fx_fail_replies import links, request, split
from tests.integration.db.test_fx_note_claim_guard import claimed_care, review
from tests.integration.db.test_mt_ins2_scoring import JudgeModel, saved_reply

LINES = ["첫째 줄이에요", "둘째 줄이에요", "셋째 줄이에요"]


class Outside:
    """AI를 부른 횟수를 세고, 부를 때 앱이 빌린 DB 연결이 없는지 봐요. during은 AI를 기다리는 사이에 일어난 일이에요."""

    def __init__(self, answer, during=None):
        self.answer, self.during, self.calls = answer, during, 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        assert db.get_engine().pool.checkedout() == 0
        if self.during:
            step, self.during = self.during, None
            step()
        return self.answer(*args) if callable(self.answer) else self.answer


@pytest.fixture
def read(monkeypatch):
    model = Outside(lambda value, now, *_: slots.fallback_preference(value, now))
    monkeypatch.setattr(slots, "read_preference", model)
    return model


def offered(engine, rid):
    with engine.connect() as conn:
        card, = [r.card_id for r in links(conn, rid) if r.kind == "consult_slots"]
        rows = conn.execute(text("""SELECT id,lower(period) AS start FROM consultation_slots
            WHERE card_id=:id AND status='proposed' ORDER BY rank"""), dict(id=card)).mappings().all()
    return card, [dict(r) for r in rows]


def consultation(engine):
    body = f"[TEST] {label(future())} 오후 3시 이후에 상담하고 싶어요."
    rid = request(engine, body, kind="consultation")
    run(engine, rid, split(body, kind="consultation"))
    return rid


# 상담 후보, 다른 시간 요청, 다시 잡기

def test_first_offer_reads_outside(seeded_db, read):
    _, rows = offered(seeded_db, consultation(seeded_db))
    assert read.calls == 1 and rows


def none_fit(client, rid, wish):
    return client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT),
                       json=dict(none_fit=True, preferred_times=wish))


def test_none_fit_twice_at_once_makes_one_new_round(seeded_db, db_client, read):
    rid = consultation(seeded_db)
    results = []
    # 첫 번째가 AI를 기다리는 사이 같은 버튼이 한 번 더 눌려 먼저 끝나요.
    read.during = lambda: results.append(none_fit(db_client, rid, "11시 이전"))
    results.append(none_fit(db_client, rid, "11시 이전"))
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    _, rows = offered(seeded_db, rid)
    assert rows and all(r["start"].astimezone(KST).hour < 11 for r in rows)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT max(round) FROM consultation_slots s JOIN cards c ON c.id=s.card_id WHERE c.request_id=:id"),
                           dict(id=rid)) == 2


def test_none_fit_stops_when_a_time_was_chosen_meanwhile(seeded_db, db_client, read):
    rid = consultation(seeded_db)
    _, rows = offered(seeded_db, rid)
    read.during = lambda: choose(db_client, auth(seed.PARENT), rid, rows[:1])
    err(none_fit(db_client, rid, "11시 이전"), 409, "INVALID_TRANSITION")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM consultation_slots WHERE id=:id"), dict(id=rows[0]["id"])) == "chosen_by_parent"


@pytest.fixture
def booked(seeded_db, db_client, read):
    rid = consultation(seeded_db)
    card, rows = offered(seeded_db, rid)
    assert choose(db_client, auth(seed.PARENT), rid, rows[:1]).status_code == 200
    response = book(db_client, auth(seed.TEACHER), card, rows[0])
    assert response.status_code == 200, response.text
    with seeded_db.begin() as conn:  # 희망을 읽어 둔 기록이 없는 옛 요청처럼 만들어요.
        conn.execute(text("UPDATE events SET detail=detail-'wish' WHERE request_id=:id"), dict(id=rid))
    read.calls = 0
    return rid, response.json()["booking"]["id"]


def cancel(client, bid, **extra):
    return client.post(f"{BASE}/consultations/{bid}/cancel", headers=auth(seed.TEACHER), json=dict(reason="[TEST] 일정", **extra))


def test_reschedule_reads_outside_and_loses_to_a_cancel(seeded_db, db_client, read, booked):
    rid, bid = booked
    read.during = lambda: cancel(db_client, bid)
    err(cancel(db_client, bid, reschedule=True), 409, "INVALID_TRANSITION")
    assert read.calls == 1
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "rejected"
        assert conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='cancelled'"), dict(id=rid)) == 1
    assert offered(seeded_db, rid)[1] == []


def test_reschedule_twice_at_once_reopens_once(seeded_db, db_client, read, booked):
    rid, bid = booked
    first = []
    read.during = lambda: first.append(cancel(db_client, bid, reschedule=True))
    err(cancel(db_client, bid, reschedule=True), 409, "INVALID_TRANSITION")
    assert first[0].status_code == 200 and len(offered(seeded_db, rid)[1]) > 0


# 놓친 이야기

@pytest.fixture
def summary(seeded_db, monkeypatch):
    with seeded_db.begin() as conn:
        for body in ("[TEST] 내일 물놀이 해요", "[TEST] 수건 챙겨 주세요"):
            conn.execute(text("""INSERT INTO feed_posts(org_id,classroom_id,author_id,lane,body,status)
                VALUES (:org,:room,:user,'class',:body,'published')"""),
                dict(org=ORG, room=seed.CLASS_STAR, user=seed.PARENT, body=body))
    model = Outside(dict(summary=LINES))
    monkeypatch.setattr(missed_rules, "OpenAIModel", lambda *a, **k: SimpleNamespace(json=model))
    return model


def saved(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT read_at,cache_key,summary FROM class_missed_reads WHERE guardian_id=:id"),
                            dict(id=seed.PARENT)).one()


def test_missed_summary_reads_outside_then_uses_the_saved_one(seeded_db, summary):
    parent = users.get_user(seed.PARENT)
    first = missed.listing(parent, seed.CLASS_STAR)
    assert (first["status"], first["summary"]) == ("ok", LINES)
    assert missed.listing(parent, seed.CLASS_STAR)["summary"] == LINES and summary.calls == 1


def test_marking_read_during_summary_is_not_undone(seeded_db, summary):
    parent = users.get_user(seed.PARENT)
    summary.during = lambda: missed.listing(parent, seed.CLASS_STAR, read=True)
    missed.listing(parent, seed.CLASS_STAR)
    row = saved(seeded_db)
    assert row.read_at and row.cache_key == "" and row.summary is None
    assert missed.listing(parent, seed.CLASS_STAR)["post_count"] == 0


def test_opening_twice_at_once_shows_both(seeded_db, summary):
    parent, inner = users.get_user(seed.PARENT), []
    summary.during = lambda: inner.append(missed.listing(parent, seed.CLASS_STAR))
    outer = missed.listing(parent, seed.CLASS_STAR)
    assert outer["summary"] == inner[0]["summary"] == saved(seeded_db).summary == LINES


# 투약·귀가 빈칸

def test_care_changed_while_reading_is_kept(db_client, seeded_db, agent, monkeypatch):
    event, item, claim = claimed_care(db_client, seeded_db, "pickup")

    def parent_fills():
        with seeded_db.begin() as conn:
            req = commands.get_request(conn, ORG, event.source_id)
            commands.update_care(conn, ORG, event.source_id, 1, {"care_detail": {**req["care_detail"], "pickup_relation": "이모"}})

    model = Outside({"pickup_relation": "할머니"}, parent_fills)
    monkeypatch.setattr(agent, "json", model)
    result = review(seeded_db, event, replace(item, claim=claim))
    assert model.calls == 1 and isinstance(result, care_service.SupersededCare)
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, ORG, event.source_id)["care_detail"]["pickup_relation"] == "이모"


# 품질 채점

def test_two_scoring_runs_save_one_score(seeded_db, monkeypatch):
    monkeypatch.setenv("QUALITY_SCORING", "all")
    with seeded_db.begin() as conn:
        saved_reply(conn)
    inner = []
    model = Outside(dict(grounded=90, complete=90, safe=90),
                    lambda: inner.append(judge.sweep(model=JudgeModel(80))))
    assert judge.sweep(model=SimpleNamespace(name="test-judge", json=model)) == 0 and inner == [1]
    with seeded_db.connect() as conn:
        assert conn.scalars(text("SELECT score FROM ai_eval_scores")).all() == [80]


# 중간에 실패한 뒤 다시 누르기

def broken_once(monkeypatch, target, name):
    """AI 답을 받은 뒤 저장하는 도중에 한 번 끊겨요."""
    real, left = getattr(target, name), [1]

    def call(*args, **kwargs):
        result = real(*args, **kwargs)
        if left:
            left.pop()
            raise RuntimeError("[TEST] 저장 중 끊김")
        return result

    monkeypatch.setattr(target, name, call)


def rounds(engine, rid):
    with engine.connect() as conn:
        return conn.scalar(text("""SELECT count(DISTINCT (card_id,round)) FROM consultation_slots
            WHERE card_id IN (SELECT id FROM cards WHERE request_id=:id)"""), dict(id=rid))


def test_none_fit_retry_after_failure_makes_one_round(seeded_db, db_client, read, monkeypatch):
    rid = consultation(seeded_db)
    _, before = offered(seeded_db, rid)
    broken_once(monkeypatch, requests, "reoffer")
    assert none_fit(db_client, rid, "11시 이전").status_code == 500
    assert offered(seeded_db, rid)[1] == before and rounds(seeded_db, rid) == 1
    assert none_fit(db_client, rid, "11시 이전").status_code == 200
    _, after = offered(seeded_db, rid)
    # 응답만 끊긴 뒤 같은 요청을 또 보내도 후보를 새로 만들지 않아요.
    assert none_fit(db_client, rid, "11시 이전").status_code == 200
    assert offered(seeded_db, rid)[1] == after and rounds(seeded_db, rid) == 2


def test_reschedule_retry_after_failure_cancels_once(seeded_db, db_client, booked, monkeypatch):
    rid, bid = booked
    broken_once(monkeypatch, requests, "reoffer")
    assert cancel(db_client, bid, reschedule=True).status_code == 500
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM consultation_bookings WHERE id=:id"), dict(id=bid)) == "confirmed"
    assert cancel(db_client, bid, reschedule=True).status_code == 200
    err(cancel(db_client, bid, reschedule=True), 409, "INVALID_TRANSITION")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='cancelled'"), dict(id=rid)) == 1
    assert rounds(seeded_db, rid) == 2


def test_missed_summary_failure_is_not_saved_then_recovers(seeded_db, summary):
    parent, summary.answer = users.get_user(seed.PARENT), {}
    assert missed.listing(parent, seed.CLASS_STAR)["status"] == "summary_failed"
    assert saved(seeded_db).summary is None
    summary.answer = dict(summary=LINES)
    assert missed.listing(parent, seed.CLASS_STAR)["status"] == "ok"
    assert saved(seeded_db).summary == LINES


def test_care_retry_after_failure_fills_once(db_client, seeded_db, agent, monkeypatch):
    event, item, claim = claimed_care(db_client, seeded_db, "pickup")
    agent.answer, item = {"pickup_relation": "할머니"}, replace(item, claim=claim)
    broken_once(monkeypatch, care_service, "care_changed")
    with pytest.raises(RuntimeError):
        review(seeded_db, event, item)
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, ORG, event.source_id)["care_detail"]["pickup_relation"] is None
    assert not isinstance(review(seeded_db, event, item), care_service.SupersededCare)
    review(seeded_db, event, item)  # 저장된 뒤 한 번 더 돌아도 AI 표시가 겹치지 않아요.
    with seeded_db.connect() as conn:
        detail = commands.get_request(conn, ORG, event.source_id)["care_detail"]
    assert detail["pickup_relation"] == "할머니" and detail["ai_read_fields"] == ["pickup_relation"]


def test_scoring_retry_after_failure_saves_one_score(seeded_db, monkeypatch):
    monkeypatch.setenv("QUALITY_SCORING", "all")
    with seeded_db.begin() as conn:
        saved_reply(conn)
    broken_once(monkeypatch, judge, "_notify")
    assert [judge.sweep(model=JudgeModel(90)) for _ in range(3)] == [0, 1, 0]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM ai_eval_scores")) == 1
