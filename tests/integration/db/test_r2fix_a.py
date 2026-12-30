"""[TEST] 추가 글로 바뀐 입력 판과 legacy 반려·선택 만료·배포 경계를 검증한다."""

from dataclasses import replace

import anyio
import pytest
from sqlalchemy import text

from app import backend
from app.core import config
from app.mock import seed
from app.modules.requests import commands, requests
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_cards import BASE, auth, create
from tests.integration.db.test_pr2fix_a import prepare_consultation
from tests.integration.db.test_pr2fix_int import QUESTION, evidence as evidence
from tests.integration.db.test_request_lock_timeout import cards_of, queued


@pytest.fixture
def design_a(db_client, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)


def follow_up(client, rid):
    response = client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                           json={"body": "[TEST] 추가 내용도 확인해 주세요."})
    assert response.status_code == 201, response.text


def test_latest_report_unlocks_manual_reply(db_client, seeded_db, design_a):
    rid, tasks = queued("[TEST] 아이가 다쳤어요")
    anyio.run(tasks)
    first, = cards_of(seeded_db, rid)
    follow_up(db_client, rid)
    old, new = cards_of(seeded_db, rid)
    assert first["id"] == old["id"] and old["kind"] == new["kind"] == "director_report"

    def instruct(card):
        return db_client.post(f"{BASE}/cards/{card['id']}/instructions", headers=auth(seed.DIRECTOR),
                              json=dict(version=1, instruction="[TEST] 직접 확인해 주세요."))

    assert instruct(old).status_code == 409
    response = instruct(new)
    assert response.status_code == 200, response.text
    assert response.json()["request"]["status"] == "awaiting_review"
    reply, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
    approved = decide(db_client, reply["id"], "edit_approve", edited_content={"text": "[TEST] 확인했어요."})
    assert approved.status_code == 200, approved.text


def test_legacy_rejection_keeps_personal_evidence(db_client, seeded_db):
    rid, cid = create(db_client, "inquiry")
    with seeded_db.begin() as conn:
        conn.execute(text("""
            UPDATE cards SET draft=draft || '{"note_evidence":[{"quote":"[TEST] 놀이"}]}'::jsonb WHERE id=:cid
        """), dict(cid=cid))
    response = decide(db_client, cid, "reject", reason_code="wrong_fact")
    assert response.status_code == 200, response.text
    old, new = cards_of(seeded_db, rid)
    assert (old["status"], new["status"]) == ("rejected", "pending")
    assert new["draft"] == dict(old["draft"], text="", no_evidence=True)
    assert new["check_result"] is None


def test_legacy_expiry_uses_transaction_time(db_client, seeded_db):
    rid, cid = create(db_client, "consultation")
    with seeded_db.begin() as conn:
        ids = conn.scalars(text("SELECT id FROM consultation_slots WHERE card_id=:cid ORDER BY rank LIMIT 2"),
                           dict(cid=cid)).all()
        early, late = ids
        conn.execute(text("""
            UPDATE consultation_slots SET status='chosen_by_parent', chosen_at=now()-interval '24 hours'
                + CASE WHEN id=:early THEN -interval '10 ms' ELSE interval '10 ms' END
            WHERE id=ANY(:ids)
        """), dict(early=early, ids=ids))
        conn.execute(text("UPDATE requests SET status='awaiting_review' WHERE id=:rid"), dict(rid=rid))
        conn.execute(text("SELECT pg_sleep(0.03)"))
        assert requests._expire(conn, commands.get_request(conn, seed.ORG, rid))["status"] == "needs_info"
        assert conn.scalars(text("""
            SELECT id FROM consultation_slots WHERE card_id=:cid AND status='chosen_by_parent'
        """), dict(cid=cid)).all() == [late]


def test_followup_frees_selected_time(db_client, seeded_db):
    url, cid, slot = prepare_consultation(db_client, seeded_db)
    other_url, _, other_slot = prepare_consultation(db_client, seeded_db)

    def choose(target, value):
        return db_client.post(target + "/slot-choices", headers=auth(seed.PARENT), json=dict(slot_ids=[value]))

    assert choose(url, slot).status_code == 200
    assert choose(other_url, other_slot).json()["error"]["code"] == "SLOT_TAKEN"
    follow_up(db_client, url.split("/")[-1])
    booking = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER),
                             json=dict(version=1, slot_id=slot))
    assert booking.status_code == 409
    assert choose(other_url, other_slot).status_code == 200
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM consultation_slots WHERE id=:id"), dict(id=slot)) == "discarded"


def test_previous_reply_leaves_inbox(db_client, seeded_db, design_a, evidence):
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    follow_up(db_client, rid)
    old, carried, new = cards_of(seeded_db, rid)  # 앞 질문과 새 글이 저마다 새 카드로 와요
    assert decide(db_client, old["id"]).status_code == 409
    assert decide(db_client, new["id"]).status_code == 200
    assert decide(db_client, carried["id"], "edit_approve", edited_content={"text": "[TEST] 물통을 준비해 주세요."}).status_code == 200
    inbox = db_client.get(f"{BASE}/cards?size=100", headers=auth(seed.TEACHER))
    assert str(old["id"]) not in {row["id"] for row in inbox.json()["items"]}
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM agent_reviews WHERE card_id=:id"), dict(id=old["id"])) == "rejected"
        assert conn.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:id"), dict(id=old["id"])) == 0


def test_empty_reproposal_asks_for_another_date(db_client, seeded_db):
    url, cid, _ = prepare_consultation(db_client, seeded_db)
    for _ in range(2):
        response = db_client.post(url + "/slot-choices", headers=auth(seed.PARENT),
                                  json=dict(none_fit=True, preferred_times="2099-01-01"))
        assert response.status_code == 200, response.text
        assert response.json()["slots"] == [] and response.json()["request"]["status"] == "needs_info"
    with seeded_db.connect() as conn:
        question, = conn.execute(text("""
            SELECT c.id, c.draft FROM agent_reviews r JOIN cards c ON c.id=r.card_id
            WHERE r.dispatch_id=(SELECT dispatch_id FROM agent_reviews WHERE card_id=:cid)
              AND r.kind='needs_info' AND c.kind='reply_draft' AND c.status='pending'
        """), dict(cid=cid)).all()
        assert question.draft["text"] == "상담은 오늘부터 14일 안의 날짜로 잡을 수 있어요. 그 안에서 가능한 날짜를 알려 주세요."
    assert len(db_client.get(url, headers=auth(seed.PARENT)).json()["messages"]) == 1
    sent = decide(db_client, question.id)
    assert sent.status_code == 200 and sent.json()["request"]["status"] == "needs_info"


def test_new_candidates_retire_unsent_question(db_client, seeded_db, monkeypatch):
    from tests.fake_supervisor import install_preference
    from tests.integration.db.test_consultations import future_day

    url, cid, _ = prepare_consultation(db_client, seeded_db)
    day = str(future_day())
    valid = f"[TEST] {day} 오후"
    install_preference(monkeypatch, {
        "[TEST] 문의": {},
        "2099-01-01": {"revision": "change", "wishes": [
            {"calendar": {"date_from": "2099-01-01", "date_to": "2099-01-01"}, "time": {}}]},
        valid: {"revision": "change", "wishes": [
            {"calendar": {"date_from": day, "date_to": day}, "time": {"part_of_day": "pm"}}]},
    })

    def propose(preference):
        result = db_client.post(url + "/slot-choices", headers=auth(seed.PARENT),
                                json=dict(none_fit=True, preferred_times=preference))
        assert result.status_code == 200, result.text
        return result.json()["slots"]

    assert propose("2099-01-01") == []
    with seeded_db.connect() as conn:
        question = conn.scalar(text("""
            SELECT card_id FROM agent_reviews WHERE kind='needs_info'
                AND dispatch_id=(SELECT dispatch_id FROM agent_reviews WHERE card_id=:cid)
        """), dict(cid=cid))
    assert question and propose(valid)
    assert decide(db_client, question).status_code == 409
    assert len(db_client.get(url, headers=auth(seed.PARENT)).json()["messages"]) == 1


def test_time_only_change_keeps_out_of_window_date_and_question(db_client, seeded_db, monkeypatch):
    from tests.fake_supervisor import install_preference
    from app.modules.consultations import slot_audit

    url, cid, _ = prepare_consultation(db_client, seeded_db)
    far = dict(date_from="2099-01-01", date_to="2099-01-01")
    calls = install_preference(monkeypatch, {
        "[TEST] 문의": {},
        "2099-01-01": {"revision": "change", "wishes": [{"calendar": far, "time": {}}]},
        "[TEST] 오후": {"revision": "change", "wishes": [
            {"calendar": {"from": 0}, "time": {"part_of_day": "pm"}}]},
    })
    for value in ("2099-01-01", "[TEST] 오후"):
        result = db_client.post(url + "/slot-choices", headers=auth(seed.PARENT),
                                json=dict(none_fit=True, preferred_times=value))
        assert result.status_code == 200, result.text
        assert result.json()["slots"] == []
        assert result.json()["request"]["status"] == "needs_info"
    assert calls[-1]["previous"] == far
    with seeded_db.connect() as conn:
        rid = url.rsplit("/", 1)[-1]
        assert slot_audit.saved_wish(conn, seed.ORG, rid) == dict(far, part_of_day="pm")
        assert conn.scalar(text("""
            SELECT count(*) FROM agent_reviews r JOIN cards c ON c.id=r.card_id
            WHERE r.dispatch_id=(SELECT dispatch_id FROM agent_reviews WHERE card_id=:cid)
              AND r.kind='needs_info' AND c.kind='reply_draft' AND c.status='pending'
        """), dict(cid=cid)) == 1
        assert not conn.scalar(text("SELECT count(*) FROM consultation_bookings WHERE request_id=:rid"), dict(rid=rid))
