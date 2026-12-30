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
    mine = db_client.get(f"{BASE}/cards?filter=needs_review&size=100", headers=auth(seed.TEACHER)).json()["items"]
    assert str(card["id"]) in [row["id"] for row in mine]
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


def test_a_booking_can_be_moved_after_the_parent_wrote(db_client, seeded_db, monkeypatch):
    model(monkeypatch, _write)
    rid, cid, bid, _ = booked(db_client, seeded_db, "a")
    write_more(db_client, rid, "[TEST] 네 감사합니다")
    run_all(seeded_db, rid, Planner("[TEST] 문의", kind="consultation"))
    assert cancel(db_client, seed.TEACHER, bid, reschedule=True).status_code == 200
    with seeded_db.connect() as conn:
        slot, version = conn.execute(text("""
            SELECT min(s.id),min(c.version) FROM consultation_slots s JOIN cards c ON c.id=s.card_id
            WHERE s.card_id=:id AND s.status='proposed'"""), dict(id=cid)).one()
    assert db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json={"slot_ids": [slot]}).status_code == 200
    again = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER), json={"version": version, "slot_id": slot})
    assert again.status_code == 200, again.text
    assert status(seeded_db, rid) == "sent_or_booked"
