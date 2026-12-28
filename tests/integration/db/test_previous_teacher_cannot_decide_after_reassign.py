"""[TEST] 재배정 뒤 결정은 현재 담당에게만 허용하고 미배정·원장 흐름은 유지한다."""

from datetime import datetime, timedelta
from uuid import uuid4

import anyio
import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.cards import cards
from app.modules.consultations import slots
from app.modules.requests import agent_stub
from tests import fake_supervisor
from tests.integration.api.helpers import err
from tests.integration.api.test_a_review_api import URL, decide as review
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_cards import BASE, auth, create
from tests.integration.db.test_consultations import future_day, prepare_chosen
from tests.integration.db.test_pr2fix_a import prepare_consultation, reassign
from tests.integration.db.test_request_lock_timeout import cards_of, queued, request_snapshot


def check_consultation(client, engine, rid, cid, slot, choice):
    reassign(client, cid)
    old = auth(seed.TEACHER)
    detail = client.get(f"{BASE}/cards/{cid}", headers=old)
    assert detail.status_code == 200
    version = detail.json()["card"]["version"]
    assert version == 2 and detail.json()["parent_choices"][0]["slot_id"] == slot
    before = request_snapshot(engine, rid)

    def submit(actor):
        if choice == "book":
            return client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(actor),
                               json=dict(version=version, slot_id=slot))
        return decide(client, cid, choice, version, actor=actor,
                      reason_code="other", reason_text="[TEST] 중복 요청")

    err(submit(seed.TEACHER), 403, "FORBIDDEN_ROLE")
    assert request_snapshot(engine, rid) == before
    with engine.connect() as conn:
        assert conn.execute(text("""
            SELECT c.assignee_id, s.teacher_id, s.status FROM cards c
            JOIN consultation_slots s ON s.card_id=c.id WHERE c.id=:cid AND s.id=:slot
        """), dict(cid=cid, slot=slot)).one() == (seed.TEACHER_OTHER, seed.TEACHER_OTHER, "chosen_by_parent")
        assert not conn.scalar(text("SELECT 1 FROM approvals WHERE card_id=:id"), dict(id=cid))
        assert not conn.scalar(text("SELECT 1 FROM consultation_bookings WHERE request_id=:id"), dict(id=rid))
    allowed = submit(seed.TEACHER_OTHER)
    assert allowed.status_code == 200, allowed.text
    expected = {"dismiss": "rejected", "reject": "needs_info", "book": "sent_or_booked"}
    assert allowed.json()["request"]["status"] == expected[choice]
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT decided_by FROM approvals WHERE card_id=:id"), dict(id=cid)) == seed.TEACHER_OTHER
        if choice == "book":
            assert conn.execute(text("""
                SELECT teacher_id,confirmed_by FROM consultation_bookings WHERE request_id=:id
            """), dict(id=rid)).one() == (seed.TEACHER_OTHER, seed.TEACHER_OTHER)


@pytest.mark.parametrize("design", ["legacy", "a"])
@pytest.mark.parametrize("choice", ["dismiss", "reject", "book"])
def test_reassigned_consultation(db_client, seeded_db, design, choice):
    if design == "a":
        url, cid, slot = prepare_consultation(db_client, seeded_db)
        chosen = db_client.post(url + "/slot-choices", headers=auth(seed.PARENT), json=dict(slot_ids=[slot]))
        assert chosen.status_code == 200, chosen.text
        rid = url.rsplit("/", 1)[-1]
    else:
        rid, cid, selected = prepare_chosen(db_client)
        slot = selected["id"]
    check_consultation(db_client, seeded_db, rid, cid, slot, choice)


@pytest.mark.parametrize("design", ["legacy", "a"])
@pytest.mark.parametrize("action", ["approve", "edit_approve", "reject", "dismiss", "hold", "resume",
                                  "escalate", "complete", "reclassify"])
def test_reassigned_reply(db_client, seeded_db, design, action, ai_draft):
    if design == "a":
        rid, (cid,), _ = prepare(seeded_db, "complaint")
    else:
        rid, cid = create(db_client, "complaint")
    reassign(db_client, cid)
    new = seed.TEACHER_OTHER
    hold = dict(reason_text="[TEST] 확인 중", hold_until=str(datetime.now(KST).date() + timedelta(days=1)))
    if action in ("resume", "complete"):
        prior = "hold" if action == "resume" else "approve"
        assert decide(db_client, cid, prior, 2, actor=new, **(hold if prior == "hold" else {})).status_code == 200
    before = request_snapshot(seeded_db, rid)
    version = before["cards"][0]["version"]

    def submit(actor):
        if action == "reclassify":
            return db_client.post(f"{BASE}/cards/{cid}/reclassify", headers=auth(actor),
                                  json=dict(version=version, risk_level="normal", reason="[TEST] 재검토"))
        extra = {"edit_approve": dict(edited_content={"text": "[TEST] 수정한 답"}),
                 "complete": dict(reason_text="[TEST] 전화 확인"), "hold": hold,
                 "reject": dict(reason_code="tone"), "dismiss": dict(reason_code="other", reason_text="[TEST] 중복")}
        return decide(db_client, cid, action, version, actor=actor, **extra.get(action, {}))

    err(submit(seed.TEACHER), 403, "FORBIDDEN_ROLE")
    assert request_snapshot(seeded_db, rid) == before
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT 1 FROM approvals WHERE card_id=:id AND decided_by=:old"),
                               dict(id=cid, old=seed.TEACHER))
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id"),
                           dict(id=rid)) == (2 if action == "complete" else 1)
    allowed = submit(new)
    assert allowed.status_code == 200, allowed.text
    if action in ("approve", "edit_approve"):
        assert allowed.json()["request"]["status"] == "sent_or_booked"


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_reassignment_between_scope_check_and_lock(db_client, seeded_db, monkeypatch, design, ai_draft):
    if design == "a":
        rid, (cid,), _ = prepare(seeded_db)
    else:
        rid, cid = create(db_client, "inquiry")
    original = cards._lock

    def change_before_lock(conn, request_id):
        monkeypatch.setattr(cards, "_lock", original)
        reassign(db_client, cid)
        return original(conn, request_id)

    monkeypatch.setattr(cards, "_lock", change_before_lock)
    err(decide(db_client, cid, "approve", 2), 403, "FORBIDDEN_ROLE")
    assert request_snapshot(seeded_db, rid)["status"] == "awaiting_review"
    assert decide(db_client, cid, "approve", 2, actor=seed.TEACHER_OTHER).status_code == 200


@pytest.mark.parametrize("choice", ["dismiss", "reject", "book"])
def test_reassigned_after_h6_confirmation(db_client, seeded_db, monkeypatch, choice):
    from tests.integration.db.test_pr2fix_int import design_a

    # 기존 실제 A 실행기 시험과 같은 설정·모델 대역을 쓴다.
    design_a.__wrapped__(monkeypatch)
    fake_supervisor.install(monkeypatch)
    monkeypatch.setattr(slots, "read_preference", fake_supervisor.rule_preference)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setenv("OPENAI_API_KEY", "[TEST]")
    rid, tasks = queued(f"[TEST] {future_day()} 상담 희망 · {fake_supervisor.MARK}", "consultation")
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert card["kind"] == "consult_slots" and card["assignee_id"] == seed.TEACHER
    url = f"{BASE}/requests/{rid}"
    parent = auth(seed.PARENT)
    slot = db_client.get(url, headers=parent).json()["consultation"]["slots"][0]["id"]
    assert db_client.post(url + "/slot-choices", headers=parent, json=dict(slot_ids=[slot])).status_code == 200
    listed = db_client.get(URL, headers=auth(seed.TEACHER))
    assert listed.status_code == 200, listed.text
    item, = listed.json()["items"]
    assert "H6" in item["reason"]
    assert review(db_client, auth(seed.TEACHER), item["id"]).status_code == 200
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT h.released_by FROM agent_holds h JOIN agent_reviews r ON r.dispatch_id=h.dispatch_id
            WHERE r.card_id=:cid AND h.code='H6'
        """), dict(cid=card["id"])).scalar_one() == seed.TEACHER
    check_consultation(db_client, seeded_db, rid, card["id"], slot, choice)


def test_unassigned_card_keeps_existing_reclassification_and_assignment(db_client, seeded_db, monkeypatch, ai_draft):
    # 실제 legacy 생성 함수가 담임을 못 찾으면 NULL 담당·unassigned 카드를 만든다.
    with monkeypatch.context() as patch:
        patch.setattr(agent_stub, "homeroom_teacher", lambda *_: None)
        response = db_client.post(BASE + "/requests", headers=auth(seed.PARENT),
                                  json=dict(client_request_id=str(uuid4()), type="inquiry",
                                            body="[TEST] 일반 요청", child_id=str(seed.CHILD)))
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    card, = cards_of(seeded_db, rid)
    cid = card["id"]
    assert (card["assignee_id"], card["status"]) == (None, "unassigned")
    err(decide(db_client, cid), 409, "INVALID_TRANSITION")
    result = db_client.post(f"{BASE}/cards/{cid}/reclassify", headers=auth(seed.TEACHER),
                            json=dict(version=1, risk_level="normal", reason="[TEST] 확인"))
    assert result.status_code == 200, result.text
    reassign(db_client, cid)
    assert decide(db_client, cid, version=3, actor=seed.TEACHER_OTHER).status_code == 200


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_director_keeps_existing_permissions(db_client, seeded_db, design):
    if design == "a":
        _, (cid,), _ = prepare(seeded_db, "complaint")
    else:
        _, cid = create(db_client, "complaint")
    reassign(db_client, cid)
    err(decide(db_client, cid, version=2, actor=seed.DIRECTOR), 403, "FORBIDDEN_ROLE")
    assert decide(db_client, cid, "dismiss", 2, actor=seed.DIRECTOR,
                  reason_code="other", reason_text="[TEST] 중복 요청").status_code == 200
