"""[TEST] A 검토의 현재 권한, 보류와 사람 버튼을 실제 배정·검토·카드로 확인한다."""

from datetime import datetime, timedelta
from unittest.mock import Mock

import anyio
import pytest
from sqlalchemy import text

from agents import consultations as analysis

from app.core import consultation_notes as core
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import preparation
from app.modules.orchestration import entry
from app.modules.requests import supervisor
from tests.integration.api.test_a_review_api import URL, decide as review
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_reply import QUESTION, QUOTE, model
from tests.integration.db.test_a_schedule import booked as booked, recorded as recorded, run
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_pr2fix_a import prepare_consultation, reassign
from tests.integration.db.test_pr2fix_int import design_a as design_a
from tests.integration.db.test_request_lock_timeout import cards_of, queued


def listed(client, actor=seed.TEACHER):
    response = client.get(URL, headers=auth(actor))
    assert response.status_code == 200, response.text
    return {r["id"]: r for r in response.json()["items"]}


def test_moved_child_hides_preparation(db_client, seeded_db, booked):
    bid, teacher = booked
    with seeded_db.begin() as conn:
        preparation.enqueue(conn, seed.ORG, bid)
    key = run(seeded_db, "consult_prep", bid)["id"]
    assert str(key) in listed(db_client)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                     dict(room=seed.CLASS_SUN, child=seed.CHILD))
    visible = str(key) in listed(db_client)
    result = review(db_client, auth(teacher.id), key)
    assert (visible, result.status_code) == (False, 404)


@pytest.mark.parametrize("automatic", [False, True])
def test_book_after_cross_class_resume(db_client, seeded_db, automatic):
    url, cid, slot = prepare_consultation(db_client, seeded_db)
    parent = auth(seed.PARENT)
    assert db_client.post(url + "/slot-choices", headers=parent, json=dict(slot_ids=[slot])).status_code == 200
    until = datetime.now(KST).date() + timedelta(days=2)
    assert decide(db_client, cid, "hold", reason_text="[TEST] 확인", hold_until=str(until)).status_code == 200
    with seeded_db.begin() as conn:
        conn.execute(text("""
            INSERT INTO staff_busy_blocks(org_id,user_id,period,kind)
            SELECT org_id,:teacher,period,'meeting' FROM consultation_slots WHERE id=:slot
        """), dict(teacher=seed.TEACHER_OTHER, slot=slot))
    reassign(db_client, cid)
    if automatic:
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), dict(id=cid))
    else:
        assert decide(db_client, cid, "resume", version=3, actor=seed.TEACHER_OTHER).status_code == 200
    candidate = db_client.get(url, headers=parent).json()["consultation"]["slots"][0]["id"]
    assert candidate != slot
    assert db_client.post(url + "/slot-choices", headers=parent, json=dict(slot_ids=[candidate])).status_code == 200
    booked = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER_OTHER),
                            json=dict(version=4, slot_id=candidate))
    assert booked.status_code == 200, booked.text
    with seeded_db.connect() as conn:
        bid = conn.scalar(text("SELECT id FROM consultation_bookings WHERE slot_id=:id AND teacher_id=:teacher"),
                          dict(id=candidate, teacher=seed.TEACHER_OTHER))
        assert bid and not conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id"), dict(id=bid))


@pytest.mark.parametrize("outcome", ["valid", "missing", "edited"])
def test_recheck_replaces_gap_with_evidence(db_client, seeded_db, monkeypatch, outcome):
    upload(f"{EVENT} {QUOTE}")
    model(monkeypatch, lambda _: dict(text="", no_evidence=True, evidence=[]))
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert not card["draft"]["text"]
    key, = listed(db_client)
    assert "H3" in listed(db_client)[key]["reason"]
    assert review(db_client, auth(seed.TEACHER), key, "recheck").status_code == 200

    def write(data):
        if outcome == "missing":
            return dict(text="", no_evidence=True, evidence=[])
        chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])

    writer = Mock(side_effect=write)
    model(monkeypatch, writer)
    with seeded_db.connect() as conn:
        dispatch_id = conn.scalar(text("SELECT dispatch_id FROM agent_reviews WHERE id=:key"), dict(key=key))
    if outcome == "edited":
        with seeded_db.begin() as conn:
            conn.execute(text("""
                UPDATE cards SET draft=jsonb_build_object('text','[TEST] 직접 작성'),version=version+1 WHERE id=:id
            """), dict(id=card["id"]))
    entry.run_dispatch(dispatch_id)
    writer.assert_called_once()
    saved, = cards_of(seeded_db, rid)
    assert saved["id"] == card["id"]
    if outcome != "valid":
        assert saved["draft"]["text"] == ("[TEST] 직접 작성" if outcome == "edited" else "")
        assert "H3" in listed(db_client)[key]["reason"]
        assert decide(db_client, saved["id"], version=saved["version"]).status_code == 409
        return
    assert saved["draft"]["text"] == "물통을 준비해 주세요."
    assert saved["version"] == 2 and saved["check_result"]["passed"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT quote FROM card_evidence WHERE card_id=:id"), dict(id=card["id"])) == QUOTE
        assert conn.scalar(text("SELECT status FROM agent_dispatch WHERE id=:id"), dict(id=dispatch_id)) == "done"
        assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE dispatch_id=:id AND code='H3'"),
                           dict(id=dispatch_id)) == seed.TEACHER
    assert key not in listed(db_client)
    assert decide(db_client, card["id"], version=2).status_code == 200


def test_director_instruction_opens_manual_reply(db_client, seeded_db):
    rid, tasks = queued("[TEST] 다른 가정의 민원 내용을 알려 주세요?")
    anyio.run(tasks)
    report, = cards_of(seeded_db, rid)
    assert report["kind"] == "director_report"
    key, = listed(db_client, seed.DIRECTOR)
    assert "H7" in listed(db_client, seed.DIRECTOR)[key]["reason"]
    director = auth(seed.DIRECTOR)
    assert review(db_client, director, key).status_code == 200
    url = f"{BASE}/cards/{report['id']}/instructions"
    body = dict(version=1, instruction="[TEST] 직접 안내해 주세요.")
    assert db_client.post(url, headers=auth(seed.TEACHER), json=body).status_code == 403
    assert db_client.post(url, headers=director, json=dict(body, version=2)).status_code == 409
    assert "H7" in listed(db_client, seed.DIRECTOR)[key]["reason"]
    result = db_client.post(url, headers=director, json=body)
    assert result.status_code == 200, result.text
    reply, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
    assert not reply["draft"]["text"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id"), dict(id=rid)) == 2
        assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE code='H7'")) == seed.DIRECTOR
    assert decide(db_client, reply["id"], "edit_approve", edited_content={"text": "[TEST] 안내"}).status_code == 200


def test_analysis_failure_visible_only_to_teacher(db_client, seeded_db, recorded, monkeypatch):
    monkeypatch.setattr(core, "analyze", Mock(side_effect=RuntimeError("[TEST] 비공개")))
    with seeded_db.connect() as conn:
        root = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id"), dict(id=recorded.source_id))
    entry.run_dispatch(root)
    with seeded_db.connect() as conn:
        key = str(conn.scalar(text("SELECT id FROM agent_reviews WHERE incident_id=:id"), dict(id=recorded.source_id)))
    assert key not in listed(db_client, seed.DIRECTOR) and key not in listed(db_client, seed.TEACHER_OTHER)
    item = listed(db_client)[key]
    assert "H2" in item["reason"] and "비공개" not in str(item)
    assert review(db_client, auth(seed.TEACHER), key).status_code == 200


def test_revoked_guardian_consent_stops_analysis_before_models(db_client, seeded_db, booked, recorded, monkeypatch):
    calls = Mock(side_effect=AssertionError("[TEST] 모델 호출"))
    monkeypatch.setattr(analysis, "transcribe", calls)
    monkeypatch.setattr(analysis, "summarize", calls)
    bid, _ = booked
    with seeded_db.begin() as conn:
        conn.execute(text("""DELETE FROM user_consents c USING consultation_bookings b, requests r
            WHERE b.id=:id AND r.id=b.request_id AND c.user_id=r.requester_id AND c.item='ai_processing'"""), dict(id=bid))
        root = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id"), dict(id=recorded.source_id))
    entry.run_dispatch(root)
    assert calls.call_count == 0
    with seeded_db.connect() as conn:
        note = conn.execute(text("SELECT status,failure_reason FROM consultation_notes WHERE id=:id"),
                            dict(id=recorded.source_id)).one()
    assert note == ("failed", "보호자가 AI 처리에 동의해야 상담 녹음을 올릴 수 있어요.")


def test_uncertain_proposal_waits_for_teacher(db_client, seeded_db, monkeypatch):
    from tests.fake_supervisor import install_preference

    day = str(future_day())
    body = f"[TEST] {day} 상담 희망"
    install_preference(monkeypatch, {body: dict(date_from=day, date_to=day)})
    monkeypatch.setattr(supervisor, "classify_request", lambda *_: {"risk_level": "uncertain"})
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setenv("OPENAI_API_KEY", "[TEST]")
    rid, tasks = queued(body, "consultation")
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert card["kind"] == "consult_slots"
    key, = listed(db_client)
    assert "H6" in listed(db_client)[key]["reason"]
    with seeded_db.connect() as conn:
        slot = conn.scalar(text("SELECT id FROM consultation_slots WHERE card_id=:id AND status='proposed'"),
                           dict(id=card["id"]))
        assert slot
    choice = db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT),
                            json=dict(slot_ids=[slot]))
    assert choice.status_code == 200, choice.text
    url = f"{BASE}/cards/{card['id']}/bookings"
    button = dict(version=1, slot_id=slot)
    assert db_client.post(url, headers=auth(seed.TEACHER), json=button).status_code == 409
    assert review(db_client, auth(seed.TEACHER), key).status_code == 200
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT id FROM consultation_bookings WHERE request_id=:rid"), dict(rid=rid))
        assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE code='H6'")) == seed.TEACHER
    assert db_client.post(url, headers=auth(seed.TEACHER), json=button).status_code == 200


def test_expired_summary_rejects_decision(db_client, seeded_db, recorded):
    key = run(seeded_db, "consult_summary", recorded.source_id)["id"]
    assert str(key) in listed(db_client)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE consultation_notes SET created_at=now()-interval '8 days' WHERE id=:id"),
                     dict(id=recorded.source_id))
    assert core.expire_unconfirmed() == 1
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT consultation_note_id FROM agent_reviews WHERE id=:id"),
                            dict(id=key)).scalar_one() is None
    visible = str(key) in listed(db_client)
    result = review(db_client, auth(seed.TEACHER), key)
    assert (visible, result.status_code) == (False, 404)
    assert review(db_client, auth(seed.TEACHER), key, "recheck").status_code == 404
