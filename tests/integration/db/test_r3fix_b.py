"""[TEST] 보호자 추가 글로 대체된 원장 보고와 상담 선택을 검증한다."""

from datetime import datetime, timedelta

import anyio
import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests.commands import get_request
from app.modules.requests.events import record
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_sources import upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_pr2fix_a import prepare_consultation
from tests.integration.db.test_pr2fix_int import QUESTION, evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a, follow_up
from tests.integration.db.test_request_lock_timeout import cards_of, queued


def parent_notices(engine, rid):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT recipient_id,card_id FROM notifications WHERE request_id=:rid AND kind='parent_message'
        """), dict(rid=rid)).all()


def read_as_plain(engine, rid, card_id):
    """접수 AI가 보통 질문으로 분류한 기록을 남겨요. 기록이 없으면 이어 쓸 때 민감한 질문으로 보고 초안을 쓰지 않아요."""
    with engine.begin() as conn:
        key = conn.scalar(text("SELECT dispatch_id FROM agent_reviews WHERE card_id=:id"), dict(id=card_id))
        record(conn, get_request(conn, seed.ORG, rid), "assigned", dispatch_id=str(key),
               flags=dict(risk_level="normal", urgency="normal", intent="ask", out_of_scope_kind=None, child_info=None))


@pytest.mark.parametrize("initial,latest,count", [
    pytest.param(QUESTION, QUESTION, 2, id="teacher_escalate"),  # 보고했던 질문도 자기 카드로 남아요
    pytest.param("[TEST] 다른 가정의 민원 내용을 알려 주세요?", "식단? 준비물?", 2, id="other_family"),
])
def test_followup_after_report_allows_reply(db_client, seeded_db, design_a, evidence, initial, latest, count):
    upload("[TEST] 식단은 비빔밥, 준비물은 물통")
    rid, tasks = queued(initial)
    anyio.run(tasks)
    if initial == QUESTION:
        reply, = cards_of(seeded_db, rid)
        read_as_plain(seeded_db, rid, reply["id"])
        raised = decide(db_client, reply["id"], "escalate")
        assert raised.status_code == 200, raised.text
    previous = cards_of(seeded_db, rid)
    assert any(c["kind"] == "director_report" and c["status"] == "pending" for c in previous)
    posted = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": latest})
    assert posted.status_code == 201, posted.text
    cards = cards_of(seeded_db, rid)
    old = {c["id"] for c in previous}
    assert all(c["status"] == "rejected" for c in cards if c["id"] in old)
    reports = [c for c in cards if c["id"] not in old and c["kind"] == "director_report"]
    assert len(reports) == (initial != QUESTION)  # 원장님이 정하기 전에 닫힌 보고는 새 글과 함께 다시 올라와요
    replies = [c for c in cards if c["id"] not in old and c not in reports]
    for report in reports:  # 원장님 결정을 기다리는 동안은 같은 접수의 답장이 모두 기다려요
        told = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR), json=dict(version=1, instruction="[TEST] 전화 주세요"))
        assert told.status_code == 200, told.text
    assert [(c["kind"], c["status"]) for c in replies] == [("reply_draft", "pending")] * count
    notices = parent_notices(seeded_db, rid)
    assert all(c["check_result"]["passed"] for c in replies)
    for card in replies:
        approved = decide(db_client, card["id"])
        assert approved.status_code == 200, (approved.text, notices, old)
    assert approved.json()["request"]["status"] == ("awaiting_review" if reports else "sent_or_booked")
    told = [n for n in notices if n[0] == seed.TEACHER]
    assert len(told) == 1 and told[0] in [(seed.TEACHER, c["id"]) for c in replies]
    assert sorted(set(notices) - set(told)) == [(seed.DIRECTOR, c["id"]) for c in reports]


def test_followup_frees_held_selection(db_client, seeded_db, monkeypatch):
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    url, cid, slot = prepare_consultation(db_client, seeded_db)
    other_url, _, other_slot = prepare_consultation(db_client, seeded_db)

    def choose(target, value):
        return db_client.post(target + "/slot-choices", headers=auth(seed.PARENT), json=dict(slot_ids=[value]))

    assert choose(url, slot).status_code == 200
    until = datetime.now(KST).date() + timedelta(days=2)
    held = decide(db_client, cid, "hold", reason_text="[TEST] 확인", hold_until=str(until))
    assert held.status_code == 200, held.text
    assert choose(other_url, other_slot).json()["error"]["code"] == "SLOT_TAKEN"
    rid = url.split("/")[-1]
    follow_up(db_client, rid)
    assert decide(db_client, cid, "resume", version=2).status_code == 409
    selected = choose(other_url, other_slot)
    with seeded_db.connect() as conn:
        state = conn.execute(text("""
            SELECT s.status,c.status,r.status FROM consultation_slots s JOIN cards c ON c.id=s.card_id
            JOIN requests r ON r.id=c.request_id WHERE s.id=:slot
        """), dict(slot=slot)).one()
    assert selected.status_code == 200, (selected.text, state)
    assert state == ("discarded", "rejected", "received")
    assert entry.run_source("request", rid)
    new, = [c for c in cards_of(seeded_db, rid) if str(c["id"]) != str(cid)]
    assert parent_notices(seeded_db, rid) == [(seed.TEACHER, new["id"])]


def test_followup_with_new_report_notifies_director(db_client, seeded_db, design_a):
    rid, tasks = queued("[TEST] 아이가 다쳤어요")
    anyio.run(tasks)
    follow_up(db_client, rid)
    old, new = cards_of(seeded_db, rid)
    assert old["status"] == "rejected"
    assert (new["kind"], new["status"]) == ("director_report", "pending")
    assert parent_notices(seeded_db, rid) == [(seed.DIRECTOR, new["id"])]
