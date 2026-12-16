"""[TEST] 답변 시험도 실제 접수와 같은 저장 경계를 사용한다."""

import pytest
from sqlalchemy import text

from agents.graphs import dispatch
from app.mock import seed
from app.modules.requests import commands
from tests.integration.db import test_a_reply as reply
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_sources import ORG
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_request_lock_timeout import cards_of


@pytest.fixture
def evidence(seeded_db, monkeypatch):
    reply.upload(f"{reply.EVENT} {reply.QUOTE}")

    def write(data):
        chunk = next(c for c in data["chunks"] if reply.QUOTE in c["content"])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=chunk["chunk_id"], quote=reply.QUOTE)])

    reply.model(monkeypatch, write)


def test_reply_can_be_approved(db_client, seeded_db, evidence):
    with seeded_db.begin() as conn:
        rid = reply.start(conn)
    reply.run(seeded_db, rid)
    card, = cards_of(seeded_db, rid)
    assert card["check_result"]["passed"]
    assert decide(db_client, card["id"]).status_code == 200


def test_director_can_instruct(db_client, seeded_db):
    with seeded_db.begin() as conn:
        rid = reply.start(conn, body="[TEST] 아이가 다쳤어요")
    reply.run(seeded_db, rid)
    report, = cards_of(seeded_db, rid)
    assert report["kind"] == "director_report"
    response = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                              json=dict(version=1, instruction="[TEST] 직접 확인해 주세요."))
    assert response.status_code == 200


def test_consult_saves_proposed_slots(seeded_db):
    day = future_day()
    with seeded_db.begin() as conn:
        rid = reply.start(conn, "consultation", f"[TEST] {day} 상담 희망")
    reply.run(seeded_db, rid)
    card, = cards_of(seeded_db, rid)
    assert card["kind"] == "consult_slots" and "slots" not in card["draft"]
    with seeded_db.connect() as conn:
        assert 1 <= conn.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id AND status='proposed'"),
                                dict(id=card["id"])) <= 3


def test_followup_before_save_discards_old_review(seeded_db, evidence, monkeypatch):
    with seeded_db.begin() as conn:
        rid = reply.start(conn)
    save = dispatch._save

    def followup(owners, event, claim, result, inputs):
        assert result.cards[0].payload["check_result"]["passed"]
        with seeded_db.begin() as conn:
            commands.append_message(conn, ORG, rid, seed.PARENT, "[TEST] 아이가 다쳤어요")
        save(owners, event, claim, result, inputs)

    monkeypatch.setattr(dispatch, "_save", followup)
    reply.run(seeded_db, rid)
    assert not cards_of(seeded_db, rid)
    with seeded_db.connect() as conn:
        assert len(commands.messages(conn, ORG, rid)) == 2
        assert not conn.scalar(text("SELECT 1 FROM agent_reviews WHERE incident_id=:id"), dict(id=rid))
