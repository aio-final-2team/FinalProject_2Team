"""[TEST] 자동 복귀 때 현재 회신과 새 배정을 기다리는 요청의 경계를 확인한다."""

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from app.core import config
from app.core.schedule import KST
from app.mock import seed
from app.modules.requests import requests
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_cards import BASE, auth, create


@pytest.mark.parametrize("design,extra", [("legacy", True), ("a", False), ("a", True)])
def test_hold_expires_before_another_draft_exists(db_client, seeded_db, monkeypatch, design, extra):
    if design == "legacy":
        rid, cid = create(db_client, "inquiry")
        cid = UUID(cid)
        monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    else:
        rid, (cid,), _ = prepare(seeded_db)
    url = f"{BASE}/requests/{rid}"
    until = datetime.now(KST).date() + timedelta(days=2)
    held = decide(db_client, cid, "hold", reason_text="[TEST] 확인", hold_until=str(until))
    assert held.status_code == 200, held.text
    if extra:
        posted = db_client.post(url + "/messages", headers=auth(seed.PARENT), json={"body": "[TEST] 추가 문의"})
        assert posted.status_code == 201, posted.text
    before = db_client.get(url, headers=auth(seed.PARENT)).json()
    if design == "a" and extra:  # 새 글이 오면 미뤄 둔 카드를 바로 닫고 새 카드가 이어 받아요. 기한까지 기다리지 않아요
        assert before["request"]["status"] == "received" and before["request"]["hold_until"] is None
        with seeded_db.connect() as conn:
            assert conn.execute(text("SELECT status,version,hold_until FROM cards WHERE id=:id"), dict(id=cid)).one() == ("rejected", 3, None)
        return
    assert before["request"]["status"] == "on_hold" and before["request"]["hold_until"] == str(until)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), dict(id=cid))
    requests.sweep_expired_requests()
    after = db_client.get(url, headers=auth(seed.PARENT)).json()
    assert after["request"]["status"] == "awaiting_review" and after["request"]["hold_until"] is None
    assert before["messages"] == after["messages"]
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT status,version,hold_until FROM cards WHERE id=:id
        """), dict(id=cid)).one() == ("pending", 3, None)
        assert conn.execute(text("""
            SELECT card_id,detail->>'automatic' FROM events WHERE request_id=:id AND action='resumed'
        """), dict(id=rid)).one() == (cid, "true")
        assert conn.scalars(text("SELECT decision FROM approvals WHERE card_id=:id"), dict(id=cid)).all() == ["hold"]
