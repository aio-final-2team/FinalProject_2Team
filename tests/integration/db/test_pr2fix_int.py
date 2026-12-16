"""[TEST] PR2 리뷰에서 막혔던 접수를 PR3의 실제 백그라운드 작업으로 처리한다."""

from dataclasses import replace

import anyio
import pytest
from sqlalchemy import text

from app.core import config, jobs
from app.mock import seed
from app.modules.requests import commands
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_reply import QUESTION, QUOTE, model
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_request_lock_timeout import cards_of, queued


@pytest.fixture(autouse=True)
def design_a(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)


@pytest.fixture
def evidence(seeded_db, monkeypatch):
    upload(f"{EVENT} {QUOTE}")

    def write(data):
        chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])

    model(monkeypatch, write)


def test_reply_approval(db_client, seeded_db, evidence):
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert (card["kind"], card["status"]) == ("reply_draft", "pending")
    assert card["check_result"]["passed"]
    with seeded_db.connect() as conn:
        assert commands.get_request(conn, seed.ORG, rid)["status"] == "awaiting_review"
        assert len(commands.messages(conn, seed.ORG, rid)) == 1
        assert conn.scalar(text("SELECT quote FROM card_evidence WHERE card_id=:id"), dict(id=card["id"])) == QUOTE
    response = decide(db_client, card["id"])
    assert response.status_code == 200, response.text
    assert response.json()["request"]["status"] == "sent_or_booked"


def test_urgent_report_instruction(db_client, seeded_db):
    rid, tasks = queued("[TEST] 아이가 다쳤어요")
    anyio.run(tasks)
    report, = cards_of(seeded_db, rid)
    assert (report["kind"], report["status"]) == ("director_report", "pending")
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        assert (req["risk_level"], req["status"]) == ("urgent", "escalated")
    response = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                              json=dict(version=1, instruction="[TEST] 직접 확인 후 회신해 주세요."))
    assert response.status_code == 200, response.text
    assert response.json()["request"]["status"] == "awaiting_review"
    reply, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
    assert reply["draft"]["text"] == ""
    approved = decide(db_client, reply["id"], "edit_approve", edited_content={"text": "[TEST] 직접 확인했어요."})
    assert approved.status_code == 200, approved.text
