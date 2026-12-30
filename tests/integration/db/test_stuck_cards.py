"""[TEST] 보호자가 방금 쓴 말은 누군가의 화면에 떠서 답할 수 있어야 하고, 이미 보낸 답과 잡힌 상담은 그대로여야 해요."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import users
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import commands
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_reply import model, run_all
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_carry_unsplit import LUNCH, MEET, Reader
from tests.integration.db.test_consultation_cancel_db import booked, cancel
from tests.integration.db.test_reply_carry import SHOES, VACATION, Planner, _open_cards, _write

HURT = "[TEST] 아이가 원에서 넘어져 머리에서 피가 나요"
ANSWER = {"text": "[TEST] 확인해서 알려 드려요."}


class Urgent(Planner):
    def json(self, system, user):
        found = super().json(system, user)
        risk = dict(risk_level="urgent", risk_category="child_safety", urgency="urgent")
        return dict(found, **risk, items=[dict(item, **risk) for item in found["items"]])


def asked(engine, body, kind="inquiry"):
    with engine.begin() as conn:
        return commands.intake(conn, users.get_user(seed.PARENT), type=kind, child_id=seed.CHILD, body=body,
                               client_request_id=str(uuid4()), trace_id="[TEST]", design="a")[0]["id"]


def write_more(client, rid, body):
    posted = client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": body})
    assert posted.status_code == 201, posted.text


def status(engine, rid):
    with engine.connect() as conn:
        return conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid))


def reports(engine, rid):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT id,version,draft FROM cards WHERE request_id=:id AND kind='director_report'
              AND status IN ('pending','in_review','unassigned')"""), dict(id=rid)).mappings().all()


def hold(client, engine, rid):
    card, = _open_cards(engine, rid)
    until = datetime.now(KST).date() + timedelta(days=5)
    held = decide(client, card["id"], "hold", card["version"], reason_text="[TEST] 확인 중", hold_until=str(until))
    assert held.status_code == 200, held.text
    return card["id"]


@pytest.mark.parametrize("kind", ["inquiry", "complaint"])
def test_writing_on_a_held_letter_can_be_answered_now(db_client, seeded_db, monkeypatch, kind):
    model(monkeypatch, _write)
    rid = asked(seeded_db, VACATION, kind)
    run_all(seeded_db, rid, Planner(VACATION, kind=kind))
    hold(db_client, seeded_db, rid)
    write_more(db_client, rid, SHOES)
    run_all(seeded_db, rid, Planner(SHOES, kind=kind))
    cards = _open_cards(seeded_db, rid)
    assert len(cards) == 2  # 미뤄 둔 질문과 새 질문
    for card in cards:
        sent = decide(db_client, card["id"], "edit_approve", card["version"], edited_content=ANSWER)
        assert sent.status_code == 200, sent.text
    assert status(seeded_db, rid) == "sent_or_booked"


def test_urgent_writing_on_a_held_letter_reaches_the_director(db_client, seeded_db, monkeypatch):
    model(monkeypatch, _write)
    rid = asked(seeded_db, VACATION)
    run_all(seeded_db, rid, Planner(VACATION))
    hold(db_client, seeded_db, rid)
    write_more(db_client, rid, HURT)
    run_all(seeded_db, rid, Urgent(HURT))
    report, *_ = reports(seeded_db, rid)
    told = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                          json=dict(version=report["version"], instruction="[TEST] 바로 전화해 주세요"))
    assert told.status_code == 200, told.text


@pytest.mark.parametrize("first", [dict(choice="edit_approve", edited_content=ANSWER),
                                   dict(choice="dismiss", reason_code="other", reason_text="[TEST] 다른 곳에서 답했어요")], ids=["sent", "dismissed"])
def test_a_draft_that_comes_after_the_first_decision_can_be_sent(db_client, seeded_db, monkeypatch, first):
    """질문만 둘이면 초안을 모아 한 번에 저장해요. 상담이 섞인 글은 항목마다 따로 써서 늦게 나오는 초안이 생겨요."""
    model(monkeypatch, _write)
    rid = asked(seeded_db, f"{VACATION}\n{MEET}\n{LUNCH}")

    class OneByOne:
        """첫 초안이 뜨자마자 담임이 보내고, 그 뒤에 둘째 초안이 나와요."""

        def __init__(self, **_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def map(self, work, keys):
            for n, key in enumerate(keys):
                work(key)
                if n == 0:
                    card, = _open_cards(seeded_db, rid)
                    sent = decide(db_client, card["id"], version=card["version"], **first)
                    assert sent.status_code == 200, sent.text
            return []

    monkeypatch.setattr(entry, "ThreadPoolExecutor", OneByOne)
    run_all(seeded_db, rid, Reader())
    late, = _open_cards(seeded_db, rid)
    sent = decide(db_client, late["id"], "edit_approve", late["version"], edited_content=ANSWER)
    assert sent.status_code == 200, sent.text
    assert status(seeded_db, rid) == "sent_or_booked"


def booking(engine, rid):
    with engine.connect() as conn:
        return conn.execute(text("SELECT id,status,period FROM consultation_bookings WHERE request_id=:id"), dict(id=rid)).one()


@pytest.mark.parametrize("answered", [True, False], ids=["answer", "no-answer"])
@pytest.mark.parametrize("said", ["[TEST] 네 감사합니다", "[TEST] 그날 못 갈 것 같아요"])
def test_writing_on_a_booked_consultation(db_client, seeded_db, monkeypatch, said, answered):
    model(monkeypatch, _write)
    rid, *_ = booked(db_client, seeded_db, "a")
    kept = booking(seeded_db, rid)
    write_more(db_client, rid, said)
    run_all(seeded_db, rid, Planner("[TEST] 문의", kind="consultation"))
    assert reports(seeded_db, rid) == [] and status(seeded_db, rid) == "sent_or_booked"
    card, = _open_cards(seeded_db, rid)
    assert mine(db_client, card["id"], seed.TEACHER)
    for choice in ("hold", "dismiss", "escalate"):  # 잡은 상담의 상태를 바꾸는 결정은 여기서 하지 않아요
        assert decide(db_client, card["id"], choice, card["version"], reason_code="other", reason_text="[TEST] 까닭",
                      **({"hold_until": str(datetime.now(KST).date() + timedelta(days=2))} if choice == "hold" else {})).status_code in (409, 422)
    done = decide(db_client, card["id"], "edit_approve", card["version"], edited_content=ANSWER) if answered else decide(
        db_client, card["id"], "complete", card["version"])
    assert done.status_code == 200, done.text
    assert _open_cards(seeded_db, rid) == [] and status(seeded_db, rid) == "sent_or_booked" and booking(seeded_db, rid) == kept
    told = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert [m["body"] for m in told["messages"]][1:] == [said, *([ANSWER["text"]] if answered else [])]
    with seeded_db.connect() as conn:
        kinds = conn.scalars(text("SELECT kind FROM notifications WHERE request_id=:id AND recipient_id=:parent"),
                             dict(id=rid, parent=seed.PARENT)).all()
    assert kinds.count("consultation_booked") == 1 and kinds.count("sent_or_booked") == answered


def mine(client, cid, actor):
    items = client.get(f"{BASE}/cards?filter=needs_review&size=100", headers=auth(actor)).json()["items"]
    return str(cid) in [row["id"] for row in items]


@pytest.mark.parametrize("moved", [False, True], ids=["booked", "choosing-again"])
@pytest.mark.parametrize("answered", [False, True], ids=["before-answer", "after-answer"])
def test_the_director_can_direct_an_urgent_letter_on_a_booked_consultation(db_client, seeded_db, monkeypatch, answered, moved):
    """지시는 담임의 답장 카드로 가고, 담임이 이미 답했으면 그 카드가 다시 열려요."""
    model(monkeypatch, _write)
    rid, _, bid, _ = booked(db_client, seeded_db, "a")
    write_more(db_client, rid, HURT)
    run_all(seeded_db, rid, Urgent(HURT, kind="consultation"))
    if moved:
        assert cancel(db_client, seed.PARENT, bid, reschedule=True).status_code == 200
    now = status(seeded_db, rid)
    card, = _open_cards(seeded_db, rid)
    if answered:
        assert decide(db_client, card["id"], "edit_approve", card["version"], edited_content=ANSWER).status_code == 200
    report, = reports(seeded_db, rid)
    assert mine(db_client, report["id"], seed.DIRECTOR)
    told = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                          json=dict(version=report["version"], instruction="[TEST] 바로 전화해 주세요"))
    assert told.status_code == 200, told.text
    assert reports(seeded_db, rid) == [] and status(seeded_db, rid) == now
    again, = _open_cards(seeded_db, rid)
    assert again["id"] == card["id"] and mine(db_client, card["id"], seed.TEACHER)
    seen = db_client.get(f"{BASE}/cards/{card['id']}", headers=auth(seed.TEACHER)).json()
    assert seen["director_instruction"]["text"] == "[TEST] 바로 전화해 주세요" and seen["card"]["after_booking"]
    assert not seen["card"]["draft"].get("text")
    assert decide(db_client, card["id"], "edit_approve", again["version"], edited_content=dict(text="[TEST] 전화드렸어요")).status_code == 200
    assert status(seeded_db, rid) == now


def test_urgent_writing_on_a_booked_consultation_reaches_both(db_client, seeded_db, monkeypatch):
    model(monkeypatch, _write)
    rid, *_ = booked(db_client, seeded_db, "a")
    write_more(db_client, rid, HURT)
    run_all(seeded_db, rid, Urgent(HURT, kind="consultation"))
    report, = reports(seeded_db, rid)
    assert "오류" not in report["draft"]["summary"]
    seen = decide(db_client, report["id"], "acknowledge", report["version"], actor=seed.DIRECTOR)
    assert seen.status_code == 200, seen.text
    card, = _open_cards(seeded_db, rid)
    sent = decide(db_client, card["id"], "edit_approve", card["version"], edited_content=ANSWER)
    assert sent.status_code == 200, sent.text
    assert status(seeded_db, rid) == "sent_or_booked" and booking(seeded_db, rid).status == "confirmed"


def choose(client, rid, **body):
    chosen = client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json=body)
    assert chosen.status_code == 200, chosen.text


@pytest.mark.parametrize("answer_at", ["choosing", "chosen", "booked"])
@pytest.mark.parametrize("choice", ["edit_approve", "complete"])
@pytest.mark.parametrize("mover", [seed.TEACHER, seed.PARENT], ids=["teacher", "parent"])
def test_a_booking_can_be_moved_after_the_parent_wrote(db_client, seeded_db, monkeypatch, mover, choice, answer_at):
    """이어 쓴 글에는 언제든 답할 수 있고, 답해도 시간을 고르고 확정하는 일은 그대로예요."""
    model(monkeypatch, _write)
    rid, cid, bid, _ = booked(db_client, seeded_db, "a")
    write_more(db_client, rid, "[TEST] 편식이 심해진 점을 여쭤볼게요")
    run_all(seeded_db, rid, Planner("[TEST] 문의", kind="consultation"))
    assert cancel(db_client, mover, bid, reschedule=True).status_code == 200
    choose(db_client, rid, none_fit=True, preferred_times="다음 주 수요일 오전 9시")

    def answer(now):
        if now == answer_at:
            card, = _open_cards(seeded_db, rid)
            assert mine(db_client, card["id"], seed.TEACHER)
            assert decide(db_client, card["id"], "dismiss", card["version"], reason_code="other", reason_text="[TEST] 까닭").status_code == 409
            before = status(seeded_db, rid)
            done = decide(db_client, card["id"], choice, card["version"], **({"edited_content": ANSWER} if choice == "edit_approve" else {}))
            assert done.status_code == 200, done.text
            assert status(seeded_db, rid) == before and _open_cards(seeded_db, rid) == []

    answer("choosing")
    with seeded_db.connect() as conn:
        slot = conn.scalar(text("SELECT min(id) FROM consultation_slots WHERE card_id=:id AND status='proposed'"), dict(id=cid))
    choose(db_client, rid, slot_ids=[slot])
    answer("chosen")
    with seeded_db.connect() as conn:
        version = conn.scalar(text("SELECT version FROM cards WHERE id=:id"), dict(id=cid))
    again = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER), json={"version": version, "slot_id": slot})
    assert again.status_code == 200, again.text
    answer("booked")
    assert status(seeded_db, rid) == "sent_or_booked"


def test_cancelling_leaves_no_card_that_cannot_be_answered(db_client, seeded_db, monkeypatch):
    model(monkeypatch, _write)
    rid, _, bid, _ = booked(db_client, seeded_db, "a")
    write_more(db_client, rid, "[TEST] 그날 못 갈 것 같아요")
    run_all(seeded_db, rid, Planner("[TEST] 문의", kind="consultation"))
    assert cancel(db_client, seed.TEACHER, bid).status_code == 200
    assert _open_cards(seeded_db, rid) == [] and status(seeded_db, rid) == "rejected"
