"""[TEST] 회신 카드 없이 안내가 끝난 legacy 문의에 보호자가 다시 글을 쓴 경우."""

from dataclasses import replace
from uuid import uuid4

from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core.pii_fields import pii_text

from app.core import config, users
from app.mock import seed
from app.modules.requests import commands, requests


def test_first_reply_after_legacy_notice_survives_switch(seeded_db, monkeypatch):
    parent = users.get_user(seed.PARENT)
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, parent, design="legacy", type="inquiry", child_id=seed.CHILD,
                                 body="[TEST] 문의", client_request_id=str(uuid4()), trace_id="[TEST]")
        conn.execute(pii_text("""
            INSERT INTO request_messages(org_id,request_id,sender_type,body)
            VALUES (:org_id,:id,'agent',:pii_value)
        """, writes={'pii_value': 'request_messages.body'}, defaults={'pii_value': '[TEST] 안내'}), req)
        conn.execute(text("UPDATE requests SET status='sent_or_booked' WHERE id=:id"), req)

    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    calls = []

    def dispatch(job, request_id, background_tasks):
        # 재작성 작업을 보낼 때 별도 연결에서도 새 카드와 요청이 함께 보여야 한다.
        with seeded_db.connect() as conn:
            card = conn.execute(pii_json("""
                SELECT id,kind,status,assignee_id,version,draft FROM cards WHERE request_id=:id
            """, reads=('cards.draft',)), req).mappings().one()
            assert (card["kind"], card["status"], card["assignee_id"]) == ("reply_draft", "pending", seed.TEACHER)
            assert (card["version"], card["draft"]) == (1, {"previous_text": "", "text": ""})
            saved = commands.get_request(conn, seed.ORG, request_id)
            assert (saved["status"], saved["assignee_id"]) == ("awaiting_review", seed.TEACHER)
            assert conn.scalars(text("SELECT action FROM events WHERE card_id=:id ORDER BY id"), card).all() == [
                "created", "returned"]
        calls.append((job, request_id, background_tasks))

    monkeypatch.setattr(requests, "dispatch", dispatch)
    result = requests.message(parent, req["id"], "[TEST] 추가 문의", background_tasks=None)
    assert calls == [("redraft", req["id"], None)]
    with seeded_db.connect() as conn:
        messages = commands.messages(conn, seed.ORG, req["id"])
        assert [m["sender_type"] for m in messages] == ["user", "agent", "user"]
        assert result == {"message": messages[-1]}
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE source_id=:id"), {"id": str(req["id"])})
