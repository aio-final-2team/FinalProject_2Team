"""[TEST] 자동 복귀 때 현재 회신과 새 배정을 기다리는 요청의 경계를 확인한다."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from db.seeds.pii import fixture_event_rows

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
    assert before["request"]["status"] == "on_hold" and before["request"]["hold_until"] == str(until)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), dict(id=cid))
    requests.sweep_expired_requests()
    after = db_client.get(url, headers=auth(seed.PARENT)).json()
    assert after["request"]["status"] == "awaiting_review" and after["request"]["hold_until"] is None
    assert before["messages"] == after["messages"]
    replaced = design == "a" and extra
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT status,version,hold_until FROM cards WHERE id=:id
        """), dict(id=cid)).one() == ("rejected" if replaced else "pending", 3, None)
        event, = fixture_event_rows(conn, "request_id=:id AND action='resumed'", dict(id=rid))
        assert (event['card_id'], json.dumps(event['detail']['automatic'])) == (None if replaced else cid, "true")
        assert conn.scalars(text("SELECT decision FROM approvals WHERE card_id=:id"), dict(id=cid)).all() == ["hold"]
