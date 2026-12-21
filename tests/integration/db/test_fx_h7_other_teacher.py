"""[TEST] 타 교사 지목은 거절하되 담임 확인용 상담 카드와 원장 보고를 함께 남긴다."""

import anyio
import pytest
from sqlalchemy import text

from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import ports, runner
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_request_lock_timeout import cards_of, queued


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_other_teacher_keeps_homeroom_card_after_switch_and_replay(db_client, seeded_db, monkeypatch, design):
    switch(monkeypatch, design)
    rid, tasks = queued("[TEST] 옆 반 선생님과 상담하고 싶어요.", "consultation")
    switch(monkeypatch, "legacy" if design == "a" else "a")
    anyio.run(tasks)
    runner.run_request(rid)
    cards = cards_of(seeded_db, rid)
    consultation = [c for c in cards if c["kind"] == "consult_slots"]
    assert len(consultation) == 1
    card, = consultation
    assert (card["assignee_id"], card["status"]) == (seed.TEACHER, "pending")
    assert db_client.get(f"{BASE}/cards/{card['id']}", headers=auth(seed.TEACHER)).status_code == 200
    if design == "a":
        blocked = db_client.post(f"{BASE}/cards/{card['id']}/decisions", headers=auth(seed.TEACHER),
                                 json={"decision": "approve", "version": card["version"]})
        assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "INVALID_TRANSITION"
    reports = [c for c in cards if c["kind"] == "director_report"]
    assert [c["assignee_id"] for c in reports] == ([seed.DIRECTOR] if design == "a" else [])
    with seeded_db.connect() as conn:
        original, reply = ports.messages(conn, seed.ORG, rid)
        assert original["sender_role"] == "parent" and reply["sender_type"] == "agent"
        assert reply["body"] == OUT_OF_SCOPE_MESSAGES["other_teacher"]
        req = ports.get_request(conn, seed.ORG, rid)
        assert req["status"] == ("escalated" if design == "a" else "needs_info")
        holds = conn.scalars(text("""
            SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:rid AND h.released_at IS NULL
        """), dict(rid=rid)).all()
        assert holds == (["H7"] if design == "a" else [])
        slots = conn.execute(text("SELECT teacher_id,status FROM consultation_slots WHERE card_id=:cid"),
                             dict(cid=card["id"])).all()
        if design == "a":
            assert not slots  # 다른 교사 지목을 담임 예약 의사로 바꾸지 않는다.
            assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE card_id=:cid"),
                               dict(cid=card["id"])) == 1
        else:
            assert 1 <= len(slots) <= 3
            assert all(s.teacher_id == seed.TEACHER and s.status == "proposed" for s in slots)
        assert not conn.scalar(text("SELECT 1 FROM consultation_bookings WHERE request_id=:rid"), dict(rid=rid))
        assert not conn.scalar(text("SELECT 1 FROM approvals WHERE card_id=ANY(:ids)"),
                               dict(ids=[c["id"] for c in cards]))


def test_other_teacher_handoff_keeps_same_card(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, tasks = queued("[TEST] 옆 반 선생님과 상담하고 싶어요.", "consultation")
    with seeded_db.connect() as conn:
        root = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid AND seq IS NULL"),
                           dict(rid=rid))
    entry.run_dispatch(root, handoff=True)
    before = [(c["id"], c["kind"]) for c in cards_of(seeded_db, rid)]
    assert sorted(kind for _, kind in before) == ["consult_slots", "director_report"]
    anyio.run(tasks)
    assert [(c["id"], c["kind"]) for c in cards_of(seeded_db, rid)] == before
