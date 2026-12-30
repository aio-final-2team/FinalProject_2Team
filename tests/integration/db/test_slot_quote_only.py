"""[TEST] 상담 희망 시간은 접수 때 뽑은 구절만 다시 읽고, 다시 잡을 때는 읽어 둔 값을 써요."""

import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import slot_audit, slots
from app.modules.requests import commands
from tests.integration.api.helpers import BASE
from tests.integration.api.test_consultations import book, choose
from tests.integration.db.test_a_reply import run, run_all
from tests.integration.db.test_a_sources import ORG
from tests.integration.db.test_consultations import auth
from tests.integration.db.test_fx_fail_preferred import future, label
from tests.integration.db.test_fx_fail_replies import links, request, split

STORY = "[TEST] 요즘 집안 사정으로 아이가 밤에 자주 울고 약도 먹어요."


@pytest.fixture
def sent(monkeypatch):
    """바깥 AI에 보낼 글만 모으고 답은 규칙 대역으로 해요."""
    texts = []

    def read(value, now, model=None, fallback=None, **_):
        texts.append(value)
        dates = {key: day for key, day in (fallback or {}).items() if key.startswith("date_")}
        return dates | (slots.fallback_preference(value, now) or {})

    monkeypatch.setattr(slots, "read_preference", read)
    return texts


@pytest.mark.parametrize("mode", ["quote", "followed", "changed_quote", "missing_quote"])
def test_only_the_wished_time_is_read_again(seeded_db, sent, mode):
    wish = f"{label(future())} 오후 3시 이후"
    body, more = f"{STORY} {wish}에 상담하고 싶어요.", f"{wish}면 좋겠어요."
    parts = [dict(quote=body, work_type="consultation", slot_quote=wish)]
    want = wish
    if mode == "followed":  # 부탁한 뒤 새 글로 때를 알리면 그 구절만 읽는다
        body = f"{STORY} 상담하고 싶어요."
        parts = [dict(quote=body, work_type="consultation", slot_quote=None),
                 dict(quote=more, work_type="consultation", slot_quote=wish, continues=True)]
    elif mode == "changed_quote":
        parts[0]["slot_quote"], want = f"{label(future())} 저녁 7시", body  # 원문에 없는 시간은 믿지 않아요.
    elif mode == "missing_quote":
        del parts[0]["slot_quote"]
        want = body
    rid = request(seeded_db, body, kind="consultation")
    if mode == "followed":
        with seeded_db.begin() as conn:
            commands.append_message(conn, ORG, rid, seed.PARENT, more)
        run_all(seeded_db, rid, split(*parts))
    if mode == "followed":
        run_all(seeded_db, rid, split(*parts))
    else:
        run(seeded_db, rid, split(*parts))
    assert sent == [want]
    with seeded_db.connect() as conn:
        card, = [r for r in links(conn, rid) if r.kind == "consult_slots"]
        starts = conn.scalars(text("SELECT lower(period) FROM consultation_slots WHERE card_id=:id"), dict(id=card.card_id)).all()
        assert starts and all(s.astimezone(KST).date() == future() and s.astimezone(KST).hour >= 15 for s in starts)
        assert STORY[7:20] not in str(conn.scalars(text("SELECT detail FROM events WHERE request_id=:id"), dict(id=rid)).all())


def test_reschedule_reuses_the_wish_read_at_intake(seeded_db, db_client, sent):
    wish = f"{label(future())} 오후 3시 이후"
    body = f"{STORY} {wish}에 상담하고 싶어요."
    rid = request(seeded_db, body, kind="consultation")
    run(seeded_db, rid, split(dict(quote=body, work_type="consultation", slot_quote=wish)))
    parent, teacher = auth(seed.PARENT), auth(seed.TEACHER)
    view = db_client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    slot = view["consultation"]["slots"][0]
    with seeded_db.connect() as conn:
        card, = [r for r in links(conn, rid) if r.kind == "consult_slots"]
    assert choose(db_client, parent, rid, [slot]).status_code == 200
    booked = book(db_client, teacher, card.card_id, slot, version=1)
    assert booked.status_code == 200, booked.text
    sent.clear()
    again = db_client.post(f"{BASE}/consultations/{booked.json()['booking']['id']}/cancel", headers=teacher,
                           json={"reason": "[TEST] 다시 잡아요", "reschedule": True})
    assert again.status_code == 200, again.text
    assert sent == []
    with seeded_db.connect() as conn:
        starts = conn.scalars(text("SELECT lower(period) FROM consultation_slots WHERE card_id=:id AND status='proposed'"),
                              dict(id=card.card_id)).all()
        assert starts and all(s.astimezone(KST).date() == future() and s.astimezone(KST).hour >= 15 for s in starts)
        found = slot_audit.last_wish(conn, ORG, rid, datetime.now(KST).date())
        assert found == {"date_from": str(future()), "date_to": str(future()), "after": "15:00"}
        # 희망한 날이 지났으면 시각만 남기고, 기록이 없는 요청은 지금처럼 글을 읽도록 None이에요.
        assert slot_audit.last_wish(conn, ORG, rid, future() + timedelta(days=1)) == {"after": "15:00"}
        assert slot_audit.last_wish(conn, ORG, seed.ORG, future()) is None


@pytest.mark.parametrize("wish,want", [("오후 3시 이후", {"after": "15:00"}), ("", {})])
def test_a_day_the_parent_did_not_ask_for_is_not_kept(seeded_db, db_client, sent, wish, want):
    body = f"[TEST] {wish} 상담하고 싶어요."
    rid = request(seeded_db, body, kind="consultation")
    run(seeded_db, rid, split(dict(quote=body, work_type="consultation", **({"slot_quote": wish} if wish else {}))))
    parent, teacher = auth(seed.PARENT), auth(seed.TEACHER)
    slot = db_client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"][0]
    with seeded_db.connect() as conn:
        card, = [r for r in links(conn, rid) if r.kind == "consult_slots"]
        assert slot_audit.last_wish(conn, ORG, rid, datetime.now(KST).date()) == want
    assert choose(db_client, parent, rid, [slot]).status_code == 200
    booked = book(db_client, teacher, card.card_id, slot, version=1)
    assert booked.status_code == 200, booked.text
    with seeded_db.begin() as conn:  # 그날은 담임이 하루 종일 바빠졌어요.
        day = conn.scalar(text("SELECT lower(period) FROM consultation_bookings WHERE request_id=:id"), dict(id=rid)).astimezone(KST).date()
        conn.execute(text("""INSERT INTO staff_busy_blocks(org_id,user_id,period,kind)
            VALUES (:org,:user,tstzrange(:start,:end,'[)'),'meeting')"""), dict(org=ORG, user=seed.TEACHER,
            start=datetime.combine(day, datetime.min.time(), KST), end=datetime.combine(day + timedelta(days=1), datetime.min.time(), KST)))
    again = db_client.post(f"{BASE}/consultations/{booked.json()['booking']['id']}/cancel", headers=teacher,
                           json={"reason": "[TEST] 다시 잡아요", "reschedule": True})
    assert again.status_code == 200, again.text
    with seeded_db.connect() as conn:
        starts = [s.astimezone(KST) for s in conn.scalars(text(
            "SELECT lower(period) FROM consultation_slots WHERE card_id=:id AND status='proposed'"), dict(id=card.card_id))]
    assert starts and all(s.date() != day and (not wish or s.hour >= 15) for s in starts)


@pytest.mark.parametrize("path", ["intake", "legacy"])
def test_conflicting_date_never_proposes_slots_and_keeps_the_parent_text(seeded_db, monkeypatch, path):
    from types import SimpleNamespace
    from app.modules.requests import agent_stub
    wish = "[TEST] 목요일 오후 5시에 상담 부탁드려요."
    day = future()
    wrong = dict(date_from=str(day), date_to=str(day), weekdays=[(day.weekday() + 1) % 7])
    seen = []
    def answer(system, user):
        seen.append(user)
        return wrong
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *a, **k: SimpleNamespace(json=answer))
    if path == "intake":
        rid = request(seeded_db, wish, kind="consultation")
        planner = split(dict(quote=wish, work_type="consultation", slot_quote=wish))
        model = SimpleNamespace(json=lambda system, user: answer(system, user) if "text" in json.loads(user)
                                else planner.json(system, user))
        run(seeded_db, rid, model)
    else:
        from uuid import uuid4
        from app.core import users
        with seeded_db.begin() as conn:
            req, _ = commands.intake(conn, users.get_user(seed.PARENT), design="legacy", type="consultation",
                                    trace_id="[TEST]", client_request_id=str(uuid4()), child_id=seed.CHILD, body=wish)
        rid = req["id"]
        fields = dict(topic_key="other", urgency="normal", risk_level="normal", risk_category=None,
                      intent="ask", out_of_scope_kind=None)
        agent_stub.run_request(rid, prepared_answer={}, prepared_fields=fields)
    assert len(seen) == 2 and all('"calendar"' in user for user in seen)
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM consultation_slots s JOIN cards c ON c.id=s.card_id WHERE c.request_id=:id"), dict(id=rid))
        assert wish in [m["body"] for m in commands.messages(conn, ORG, rid)]


@pytest.mark.parametrize("busy", [False, True])
def test_parent_is_told_when_no_slot_matches_the_wished_time(seeded_db, db_client, sent, busy):
    """바란 오전이 비어 있으면 오후 후보를 안내하고, 후보에 오후가 섞여도 표시해요."""
    day, wish = future(), f"{label(future())} 오전"
    if busy:
        with seeded_db.begin() as conn:
            conn.execute(text("""INSERT INTO staff_busy_blocks(org_id,user_id,period,kind) VALUES (:org,:teacher,
                tstzrange(CAST(:day AS date)::timestamp AT TIME ZONE 'Asia/Seoul',
                          (CAST(:day AS date)+time '12:00') AT TIME ZONE 'Asia/Seoul','[)'),'class')"""),
                         dict(org=ORG, teacher=seed.TEACHER, day=day))
    body = f"[TEST] {wish}에 상담하고 싶어요."
    rid = request(seeded_db, body, kind="consultation")
    run(seeded_db, rid, split(dict(quote=body, work_type="consultation", slot_quote=wish)))
    view = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()["consultation"]
    hours = [datetime.fromisoformat(s["period"]["start"]).astimezone(KST).hour for s in view["slots"]]
    assert hours and all(hour >= 12 for hour in hours) is busy
    assert view["off_wish"] is any(hour >= 12 for hour in hours)
