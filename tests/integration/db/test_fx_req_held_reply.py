"""[TEST] 새 글이 와도 보류에 묶여 있던 예전 자료는 만료 때 이전 판 회신을 다시 열지 않는다."""

from dataclasses import replace
from datetime import datetime, timedelta

import anyio
import pytest
from sqlalchemy import text

from app.core import config
from app.core.schedule import KST
from app.mock import seed
from app.modules.requests import requests
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_pr2fix_int import QUESTION, evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a, follow_up
from tests.integration.db.test_request_lock_timeout import cards_of, queued


@pytest.mark.parametrize("expiry", ["detail", "sweep"])
def test_expiry_does_not_reopen_superseded_reply(db_client, seeded_db, design_a, evidence, monkeypatch, expiry):
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    first, = cards_of(seeded_db, rid)
    old = first["id"]
    until = datetime.now(KST).date() + timedelta(days=2)
    held = decide(db_client, old, "hold", reason_text="[TEST] 확인 중", hold_until=str(until))
    assert held.status_code == 200, held.text
    follow_up(db_client, rid)
    previous, *replies = cards_of(seeded_db, rid)  # 보류한 질문과 새 글이 저마다 새 카드로 와요
    assert len(replies) == 2
    assert previous["id"] == old and previous["status"] == "rejected"
    with seeded_db.begin() as conn:  # 지금은 새 글이 오면 바로 닫는다. 그러기 전에 묶인 채 남은 모양을 만든다
        conn.execute(text("UPDATE cards SET status='on_hold',hold_until=:until,closed_at=NULL WHERE id=:id"), dict(id=old, until=until))
        conn.execute(text("UPDATE agent_reviews SET status='pending' WHERE card_id=:id"), dict(id=old))
        conn.execute(text("UPDATE requests SET status='on_hold' WHERE id=:id"), dict(id=rid))
    assert decide(db_client, old, "resume", version=3).status_code == 409
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), dict(id=old))
    if expiry == "sweep":
        requests.sweep_expired_requests()
    detail = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert detail["request"]["status"] == "awaiting_review" and detail["request"]["hold_until"] is None
    assert len(detail["messages"]) == 2
    for reply in replies:
        approved = decide(db_client, reply["id"], "edit_approve", edited_content={"text": "[TEST] 확인했어요."})
        assert approved.status_code == 200, approved.text
    assert approved.json()["request"]["status"] == "sent_or_booked"
    inbox = db_client.get(f"{BASE}/cards?size=100", headers=auth(seed.TEACHER))
    assert str(old) not in {row["id"] for row in inbox.json()["items"]}
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT c.status,c.hold_until,c.version,r.status FROM cards c JOIN agent_reviews r ON r.card_id=c.id
            WHERE c.id=:id
        """), dict(id=old)).one() == ("rejected", None, 4, "rejected")
        assert conn.scalars(text("SELECT decision FROM approvals WHERE card_id=:id"), dict(id=old)).all() == ["hold"]
        for table, condition in (("events", "action='resumed' AND to_status IS NOT NULL"), ("notifications", "kind='hold_resumed'")):
            resumed, = conn.scalars(text(f"SELECT card_id FROM {table} WHERE request_id=:rid AND {condition}"), dict(rid=rid))
            assert resumed in [reply["id"] for reply in replies]
