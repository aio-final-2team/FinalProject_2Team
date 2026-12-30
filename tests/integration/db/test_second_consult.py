"""[TEST] 상담 요청 한 글에서 따로 부탁한 둘째 상담은 담임에게 '상담 부탁'으로 남고, 이어 가면 자기 요청에서 시간을 잡는다."""

import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.requests import commands
from tests.integration.api.helpers import BASE
from tests.integration.db.test_a_reply import ORG, run_all, start
from tests.integration.db.test_cards import auth

FIRST, SECOND = "낮잠 문제로 선생님이랑 상담하고 싶어요.", "애 아빠도 따로 통화 상담 원해요."
THANKS = "네, 감사합니다."
PLAIN = dict(topic_key="other", urgency="normal", risk_level="normal", intent="ask", child_info=None, out_of_scope_kind=None)


class Items:
    """감독 AI가 나눈 항목을 정해 준다. 항목은 글이나 (글, 바꿀 칸)이다."""

    def __init__(self, *parts):
        self.parts = [part if isinstance(part, tuple) else (part, {}) for part in parts]

    def json(self, system, user):
        return dict(PLAIN, items=[dict(PLAIN, work_type="consultation", quote=quote, slot_quote=None) | more
                                  for quote, more in self.parts])


def ask(engine, body=f"{FIRST} {SECOND}", *parts):
    with engine.begin() as conn:
        rid = start(conn, "consultation", body)
    run_all(engine, rid, Items(*(parts or (FIRST, SECOND))))
    return rid


def add(engine, rid, body, *parts):
    """보호자가 새 글을 쓰고 감독 AI가 그 판을 다시 읽는다."""
    with engine.begin() as conn:
        commands.append_message(conn, ORG, rid, seed.PARENT, body)
    run_all(engine, rid, Items(*(parts or (body,))))


def asks(client, who=seed.TEACHER):
    """선생님 화면에 남은 '상담 부탁'이다."""
    rows = client.get(f"{BASE}/staff/reviews?size=100", headers=auth(who)).json()["items"]
    return [row for row in rows if "create_followup" in row["allowed_actions"]]


def go_on(client, row, who=seed.TEACHER):
    response = client.post(f"{BASE}/staff/reviews/{row['id']}/decisions", headers=auth(who),
                           json=dict(version=row["version"], action="create_followup"))
    assert response.status_code == 200, response.text
    return response.json()["followup_request_id"]


def offered(client, rid):
    """보호자 화면에 보이는 시간이다."""
    view = client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    return [(slot["id"], slot["period"]["start"]) for slot in (view["consultation"] or {}).get("slots", [])]


def choose(client, rid, slot):
    return client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json=dict(slot_ids=[slot]))


def bookings(engine, *rids):
    with engine.connect() as conn:
        return {str(row.request_id): row for row in conn.execute(text(
            "SELECT id,request_id,status FROM consultation_bookings WHERE request_id=ANY(:ids)"), dict(ids=list(rids)))}


def book(client, engine, rid, at=0):
    """보호자가 시간을 고르고 담임이 확정한다."""
    slot, begins = offered(client, rid)[at]
    chosen = choose(client, rid, slot)
    assert chosen.status_code == 200, chosen.text
    with engine.connect() as conn:
        card = conn.execute(text("""
            SELECT c.id,c.version FROM cards c JOIN consultation_slots s ON s.card_id=c.id WHERE s.id=:slot
        """), dict(slot=slot)).one()
    booked = client.post(f"{BASE}/cards/{card.id}/bookings", headers=auth(seed.TEACHER),
                         json=dict(version=card.version, slot_id=slot))
    assert booked.status_code == 200, booked.text
    assert booked.json()["request"]["status"] == "sent_or_booked"
    return begins


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    """이어 간 요청의 AI 작업은 시험이 직접 부른다."""
    from app.api.routes import agent_reviews

    monkeypatch.setattr(agent_reviews.jobs, "dispatch_if_a", lambda *_: None)


def test_both_consultations_get_their_own_time(seeded_db, db_client):
    rid = ask(seeded_db)
    times = [begins for _, begins in offered(db_client, rid)]
    assert 1 <= len(times) == len(set(times)) <= 3  # 같은 시각을 두 번 보이지 않는다
    row, = asks(db_client)
    assert (row["request_preview"], row["target"]["card_id"]) == (SECOND, None)
    first = book(db_client, seeded_db, rid)
    row, = asks(db_client)  # 첫 상담을 확정해도 둘째 부탁은 남는다
    second = go_on(db_client, row)
    assert second != str(rid) and not asks(db_client)
    with seeded_db.connect() as conn:
        assert [m["body"] for m in commands.messages(conn, ORG, second)] == [SECOND]
    run_all(seeded_db, second, Items(SECOND))
    assert book(db_client, seeded_db, second) != first
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM consultation_bookings WHERE request_id=ANY(:ids)"),
                           dict(ids=[str(rid), second])) == 2


@pytest.mark.parametrize("moved", [True, False], ids=["moved", "waiting"])
@pytest.mark.parametrize("parts", [(THANKS,), (FIRST, SECOND, THANKS)], ids=["new-text", "whole-talk"])
def test_a_new_message_neither_drops_nor_repeats_it(seeded_db, db_client, moved, parts):
    rid = ask(seeded_db)
    if moved:
        second = go_on(db_client, asks(db_client)[0])
        run_all(seeded_db, second, Items(SECOND))
    add(seeded_db, rid, THANKS, *parts)
    left = [row["request_preview"] for row in asks(db_client)]
    assert left.count(SECOND) == (0 if moved else 1)
    times = [begins for _, begins in offered(db_client, rid)]
    assert times and len(times) == len(set(times))
    if not moved:
        row = next(row for row in asks(db_client) if row["request_preview"] == SECOND)
        second = go_on(db_client, row)
        with seeded_db.connect() as conn:  # 뒤에 온 글은 딸려 가지 않는다
            assert [m["body"] for m in commands.messages(conn, ORG, second)] == [SECOND]


def test_a_refused_first_leaves_the_second_with_the_teacher(seeded_db, db_client):
    ask(seeded_db, f"{FIRST} {SECOND}", (FIRST, dict(out_of_scope_kind="other_family")), SECOND)
    second = go_on(db_client, asks(db_client)[0])
    run_all(seeded_db, second, Items(SECOND))
    book(db_client, seeded_db, second)


def test_an_unclear_risk_is_judged_again_in_its_own_request(seeded_db, db_client):
    rid = ask(seeded_db, f"{FIRST} {SECOND}", FIRST, (SECOND, dict(risk_level="uncertain")))
    row, = asks(db_client)
    assert row["reason"].startswith("H6")
    assert row["confirm_resolves"] is True  # 확인은 '이어 가지 않기'라 그 부탁이 끝난다
    second = go_on(db_client, row)
    assert not asks(db_client)
    with seeded_db.connect() as conn:
        held = conn.scalar(text("""
            SELECT count(*) FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:id AND h.released_at IS NULL"""), dict(id=rid))
    assert held == 0
    run_all(seeded_db, second, Items(SECOND))
    book(db_client, seeded_db, second)


@pytest.mark.parametrize("closed", ["sent_or_booked", "completed", "rejected"])
def test_the_ask_stays_with_the_teacher_after_the_first_is_over(seeded_db, db_client, closed):
    rid = ask(seeded_db)
    book(db_client, seeded_db, rid)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE requests SET status=:status WHERE id=:id"), dict(status=closed, id=rid))
    row, = asks(db_client)
    assert row["request_preview"] == SECOND
    second = go_on(db_client, row)
    run_all(seeded_db, second, Items(SECOND))
    book(db_client, seeded_db, second)


@pytest.mark.parametrize("cancelled", ["first", "second", "first-before-the-second-goes-on"])
def test_cancelling_one_leaves_the_other(seeded_db, db_client, cancelled):
    rid, second = str(ask(seeded_db)), None
    book(db_client, seeded_db, rid)
    if not cancelled.endswith("goes-on"):
        second = go_on(db_client, asks(db_client)[0])
        run_all(seeded_db, second, Items(SECOND))
        book(db_client, seeded_db, second)
    gone, left = (second, rid) if cancelled == "second" else (rid, second)
    response = db_client.post(f"{BASE}/consultations/{bookings(seeded_db, gone)[gone].id}/cancel", headers=auth(seed.TEACHER),
                              json=dict(reason="그날 행사가 생겼어요."))
    assert response.status_code == 200, response.text
    if left:
        assert {key: row.status for key, row in bookings(seeded_db, rid, second).items()} == {gone: "cancelled", left: "confirmed"}
        with seeded_db.connect() as conn:
            assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=left)) == "sent_or_booked"
    else:
        row, = asks(db_client)
        assert row["request_preview"] == SECOND


def test_the_same_time_is_never_booked_twice(seeded_db, db_client):
    rid = str(ask(seeded_db))
    second = go_on(db_client, asks(db_client)[0])
    run_all(seeded_db, second, Items(SECOND))
    one, two = (dict((begins, slot) for slot, begins in offered(db_client, key)) for key in (rid, second))
    same = min(one.keys() & two.keys())  # 아직 아무도 고르지 않은 시각은 두 요청에 모두 보인다
    assert choose(db_client, rid, one[same]).status_code == 200
    taken = choose(db_client, second, two[same])
    assert (taken.status_code, taken.json()["error"]["code"]) == (409, "SLOT_TAKEN")
    other = min(two.keys() - {same})
    assert choose(db_client, second, two[other]).status_code == 200


def test_a_message_that_arrives_midway_does_not_drop_it(seeded_db, db_client, monkeypatch):
    """담당이 시간을 찾는 사이 새 글이 오면 그 판은 버린다. 둘째 부탁은 그래도 남고 두 번 생기지 않는다."""
    from agents.graphs.role_tools import Toolbox

    work, rid = Toolbox.read_wish, None

    def interrupted(toolbox, *args):
        monkeypatch.setattr(Toolbox, "read_wish", work)
        with seeded_db.begin() as conn:
            commands.append_message(conn, ORG, toolbox.incident.source_id, seed.PARENT, THANKS)
        return work(toolbox, *args)

    monkeypatch.setattr(Toolbox, "read_wish", interrupted)
    rid = ask(seeded_db)
    assert [row["request_preview"] for row in asks(db_client)] == [SECOND]
    run_all(seeded_db, rid, Items(FIRST, SECOND, THANKS))
    assert [row["request_preview"] for row in asks(db_client)].count(SECOND) == 1


def test_a_failed_worker_does_not_drop_it(seeded_db, db_client, monkeypatch):
    from agents.graphs import dispatch

    def broken(*args):
        raise RuntimeError("[TEST]")

    monkeypatch.setattr(dispatch, "run_worker", broken)
    ask(seeded_db)
    assert [row["request_preview"] for row in asks(db_client)] == [SECOND]


def test_the_new_homeroom_teacher_goes_on(seeded_db, db_client):
    """담임이 바뀌면 지금 담임에게 남는다."""
    ask(seeded_db)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE classroom_staff SET user_id=:new WHERE user_id=:old AND classroom_id=:room"),
                     dict(new=seed.TEACHER_AIDE, old=seed.TEACHER, room=seed.CLASS_STAR))
    assert not asks(db_client)
    second = go_on(db_client, asks(db_client, seed.TEACHER_AIDE)[0], seed.TEACHER_AIDE)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT assignee_id FROM requests WHERE id=:id"), dict(id=second)) == seed.TEACHER_AIDE


def test_two_consults_ai_really_split_both_reach_the_teacher(seeded_db, db_client):
    """실제 AI가 둘로 나눈 답을 그대로 쓴다. 전에는 상담으로 보낸 글에서 둘째 상담이 아무에게도 보이지 않았다."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "data/evaluation/결정_근거/2026-12-30/한_글의_두_상담/raw/before.jsonl"
    row = next(r for r in map(json.loads, path.read_text().splitlines()) if r["id"] == "consultation")
    body = "[TEST] 1월 7일 친구 관계로 상담을 잡아 주세요. 식습관은 별도로 다른 날 상담을 잡고 싶어요."

    class Real:
        def json(self, system, user):
            return row["proposal"]

    with seeded_db.begin() as conn:
        rid = start(conn, "consultation", body)
    run_all(seeded_db, rid, Real())
    assert offered(db_client, rid)
    second, = asks(db_client)
    assert second["request_preview"] == "식습관은 별도로 다른 날 상담을 잡고 싶어요."
    followup = go_on(db_client, second)
    run_all(seeded_db, followup, Items("식습관은 별도로 다른 날 상담을 잡고 싶어요."))
    assert offered(db_client, followup)
