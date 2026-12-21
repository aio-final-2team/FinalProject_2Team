"""[TEST] 카드 저장을 위임해도 기존 회신과 두 경로의 자동 복귀 결과가 같아야 한다."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text
from db.seeds.pii import fixture_event_rows
from app.core.pii_fields import pii_json

from app.core.pii_fields import pii_text

from app.core import users
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.documents import public_sources
from app.modules.requests import commands, requests


def start(conn, *, design="legacy", kind="complaint", card_kind="reply_draft", teacher=seed.TEACHER):
    req, _ = commands.intake(conn, users.get_user(seed.PARENT), design=design, type=kind,
                             child_id=seed.CHILD, body="[TEST] 질문", client_request_id=str(uuid4()), trace_id="[TEST]")
    card = conn.execute(pii_json("""
        INSERT INTO cards(org_id,request_id,kind,assignee_id,status,draft,check_result,check_attempts,version)
        VALUES (:org,:rid,:kind,:teacher,'pending',CAST(:_pii_draft AS jsonb),CAST(:_pii_check_result AS jsonb),2,4)
        RETURNING *
    """, reads=('cards.draft', 'cards.check_result'), writes={'_pii_draft': 'cards.draft', '_pii_check_result': 'cards.check_result'}, defaults={'_pii_draft': '{"text":"답변","source":"기존"}', '_pii_check_result': '{"passed": true}'}), dict(org=seed.ORG, rid=req["id"], kind=card_kind, teacher=teacher)).mappings().one()
    return req, dict(card)


def test_legacy_law_appends_once_and_isolates_failed_insert(seeded_db, monkeypatch):
    with seeded_db.begin() as conn:
        req, card = start(conn)
        req["risk_category"] = public_sources.SAFETY_LAW
        evidence = dict(score=1.0, quote="[TEST] 인용")
        monkeypatch.setattr(public_sources, "law_evidence", lambda *args, **kwargs: evidence)
        for content in ("기존", "추가"):
            evidence["chunk_id"] = public_sources.store_public(
                conn, seed.ORG, "law", content, "https://example.org", "2026-01-01", "제1조", content)
            evidence["quote"] = content
            public_sources.attach_law_evidence(conn, card, req)
        evidence["quote"] = "중복"
        public_sources.attach_law_evidence(conn, card, req)
        assert cards.get_card(conn, seed.ORG, card["id"]) == card

        evidence["chunk_id"] = -1  # 없는 조각의 FK 오류는 저장점 안에서만 취소한다.
        public_sources.attach_law_evidence(conn, card, req)
        assert cards.get_card(conn, seed.ORG, card["id"]) == dict(card, draft=dict(card["draft"], law_unchecked=True))
        assert conn.execute(pii_text("""
            SELECT rank,quote,score FROM card_evidence WHERE card_id=:id ORDER BY rank
        """, reads=('card_evidence.quote',)), card).all() == [(1, "기존", 1.0), (2, "추가", 1.0)]


@pytest.mark.parametrize("design,kind,status", [
    ("legacy", "consult_slots", "awaiting_review"),
    ("a", "consult_slots", "needs_info"),
    ("legacy", "director_report", "on_hold"),
])
def test_expired_hold_resumes_once(seeded_db, design, kind, status):
    with seeded_db.begin() as conn:
        req, card = start(conn, design=design, kind="consultation", card_kind=kind)
        conn.execute(text("UPDATE requests SET status='on_hold' WHERE id=:id"), req)
        conn.execute(text("UPDATE cards SET status='on_hold',hold_until=CURRENT_DATE+1 WHERE id=:id"), card)
        held = commands.get_request(conn, seed.ORG, req["id"])
        assert requests._expire(conn, held)["status"] == "on_hold"
        assert cards.get_card(conn, seed.ORG, card["id"])["version"] == 4

        later = conn.execute(text("""
            INSERT INTO cards(org_id,request_id,kind,assignee_id,status,hold_until)
            VALUES (:org_id,:id,'reply_draft',:assignee_id,'on_hold',CURRENT_DATE+1) RETURNING *
        """), req).mappings().one()
        conn.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), card)
        resumed = requests._expire(conn, held)
        assert requests._expire(conn, resumed)["status"] == status
        assert cards.get_card(conn, seed.ORG, later["id"]) == later
        saved = cards.get_card(conn, seed.ORG, card["id"])
        assert (saved["status"], saved["version"], saved["hold_until"]) == ("pending", 5, None)
        assert (saved["draft"], saved["check_result"]) == (card["draft"], card["check_result"])
        assert [json.dumps(r['detail']['automatic']) for r in fixture_event_rows(
            conn, "card_id=:id AND action='resumed'", card)] == ["true"]
        assert len(commands.messages(conn, seed.ORG, req["id"])) == 1


@pytest.mark.parametrize("teacher,status", [(seed.TEACHER, "pending"), (None, "unassigned")])
def test_legacy_messages_reopen_same_reply_and_keep_previous_text(seeded_db, monkeypatch, teacher, status):
    with seeded_db.begin() as conn:
        req, card = start(conn, teacher=teacher)
        conn.execute(text("UPDATE requests SET status='sent_or_booked',parent_confirmed_at=now() WHERE id=:id"), req)
        conn.execute(text("UPDATE cards SET status='done',closed_at=now() WHERE id=:id"), card)
        older = conn.execute(text("""
            INSERT INTO cards(org_id,request_id,kind,status,created_at)
            VALUES (:org_id,:id,'reply_draft','rejected',now()-interval '1 day') RETURNING *
        """), req).mappings().one()
    calls = []
    monkeypatch.setattr(requests, "dispatch", lambda *args: calls.append(args))
    parent = users.get_user(seed.PARENT)
    for version, body in enumerate(("[TEST] 추가", "[TEST] 다시 추가"), 5):
        response = requests.message(parent, req["id"], body, background_tasks=None)
        with seeded_db.connect() as conn:
            latest = commands.messages(conn, seed.ORG, req["id"])[-1]
            assert response == {"message": latest}
            assert (latest["body"], latest["sender_role"]) == (body, "parent")
            assert cards.get_card(conn, seed.ORG, older["id"]) == older
            saved = cards.get_card(conn, seed.ORG, card["id"])
            assert (saved["status"], saved["version"], saved["check_attempts"]) == (status, version, 2)
            assert saved["closed_at"] is saved["hold_until"] is saved["check_result"] is None
            assert saved["draft"] == {"previous_text": "답변", "text": "", "source": "기존"}
            current = commands.get_request(conn, seed.ORG, req["id"])
            assert (current["status"], current["parent_confirmed_at"]) == ("awaiting_review", None)
            assert conn.scalars(text("""
                SELECT card_id FROM events WHERE request_id=:id AND action='returned' ORDER BY id
            """), req).all() == [card["id"]] * (version - 4)
    assert calls == [("redraft", req["id"], None)] * 2
