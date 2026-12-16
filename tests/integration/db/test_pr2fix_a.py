"""[TEST] 상담·접수·카드의 시작 경로별 회귀 시험."""

from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_consultations import prepare_chosen


def reassign(client, cid):
    result = client.post(f"{BASE}/cards/{cid}/reassign", headers=auth(seed.DIRECTOR),
                         json=dict(assignee_id=str(seed.TEACHER_OTHER), reason="[TEST] 인계"))
    assert result.status_code == 200, result.text


def test_legacy_reassign_ignores_new_teacher_preferences(db_client, seeded_db):
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM staff_busy_blocks"))
        conn.execute(text("""
            INSERT INTO memory_rules (org_id,owner_id,reason_code,rule_text,rule_json,status)
            VALUES (:org,:owner,'slot_unavailable','[TEST] 오후부터','{"after":"16:00"}','active')
        """), dict(org=seed.ORG, owner=seed.TEACHER_OTHER))
    rid, cid, slot = prepare_chosen(db_client)
    reassign(db_client, cid)
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT teacher_id,status FROM consultation_slots WHERE id=:id"),
                            dict(id=slot["id"])).one() == (seed.TEACHER_OTHER, "chosen_by_parent")
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "awaiting_review"


def test_legacy_redraft_keeps_attempts_and_document_event(db_client, seeded_db):
    from app.modules.documents import reply_service
    from app.modules.requests import commands
    from tests.integration.db.test_cards import create

    rid, cid = create(db_client, "inquiry")
    with seeded_db.begin() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        card = conn.execute(text("""
            UPDATE cards SET check_attempts=2,draft='{"previous_text":"[TEST] 이전","text":""}'
            WHERE id=:cid RETURNING *
        """), dict(cid=cid)).mappings().one()
        result = dict(text="[TEST] 새 답", no_evidence=False, conflict=False, evidence=[])
        saved = reply_service.replace_reopened(conn, req, card, result)
        event = conn.execute(text("""
            SELECT agent_name,detail FROM events WHERE card_id=:cid AND action='drafted' ORDER BY id DESC LIMIT 1
        """), dict(cid=cid)).one()
        assert (saved["check_attempts"], event.agent_name, event.detail.get("redraft")) == (2, "document", True)
        assert "card_version" not in event.detail
        assert saved["version"] == card["version"] + 1
