"""[TEST] 상담 준비의 사적 근거는 현재 담임 조회에서만 조립해요."""

from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core.pii_fields import pii_text

from app.core import users
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import preparation as prep
from tests.integration.api.test_a_review_api import URL
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.db.test_a_schedule import booked as booked, run
from tests.integration.db.test_cards import auth


def test_private_evidence_reaches_only_current_booking_teacher(db_client, seeded_db, booked, monkeypatch):
    bid, teacher = booked
    now = datetime.now(KST)
    prior, _ = booking(SimpleNamespace(engine=seeded_db), now - timedelta(days=3), status="done")
    cancelled, _ = booking(SimpleNamespace(engine=seeded_db), now - timedelta(days=1), status="cancelled")
    with seeded_db.begin() as conn:
        req = conn.scalar(text("SELECT request_id FROM consultation_bookings WHERE id=:id"), dict(id=bid))
        conn.execute(text("""UPDATE consultation_bookings SET expected_end_at=upper(period)+interval '10 minutes'
            WHERE id=:id"""), dict(id=bid))
        conn.execute(pii_json("""INSERT INTO consultation_notes(org_id,booking_id,created_by,status,content,
            ai_original,confirmed_at,confirmed_by) VALUES (:org,:bid,:teacher,'confirmed',CAST(:_pii_content AS jsonb),CAST(:_pii_ai_original AS jsonb),now(),:teacher)""", writes={'_pii_content': 'consultation_notes.content', '_pii_ai_original': 'consultation_notes.ai_original'}, defaults={'_pii_content': '{"summary":"[TEST] 이전 식사 상담"}', '_pii_ai_original': '{}'}),
            dict(org=seed.ORG, bid=prior, teacher=teacher.id))
        message = conn.scalar(pii_text("""INSERT INTO request_messages(org_id,request_id,sender_type,sender_id,body)
            VALUES (:org,:req,'user',:parent,:pii_value) RETURNING id""", writes={'pii_value': 'request_messages.body'}, defaults={'pii_value': '[TEST] 16시에서 17시로 변경할 수 있나요?'}),
            dict(org=seed.ORG, req=req, parent=seed.PARENT))
        care = uuid4()
        conn.execute(pii_text("""INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,
            type,body,status,created_at) VALUES (:id,:org,:room,:child,:parent,:key,'pickup',
            :pii_value,'received',:now)""", writes={'pii_value': 'requests.body'}, defaults={'pii_value': '[TEST] 16시 귀가 신청'}),
            dict(id=care, org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD,
                 parent=seed.PARENT, key=str(care), now=now - timedelta(days=2)))
        record = conn.scalar(pii_text("""INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,:pii_value,:teacher) RETURNING id""", writes={'pii_value': 'daily_records.body'}, defaults={'pii_value': '[TEST] 채소를 맛봄 010-1234-5678'}),
            dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD,
                 day=now.date() - timedelta(days=2), teacher=teacher.id))
        memo = prep.private_memo(conn, seed.ORG, teacher, bid)
        evidence = memo.get("evidence", [])
        assert {e["source"] for e in evidence} >= {
            "consultation_booking", "consultation_summary", "consultation_message", "care_request", "daily_record"}
        assert any(e.get("record_id") == str(record) and e["record_date"] == str(now.date() - timedelta(days=2))
                   for e in evidence)
        assert any(e.get("request_id") == str(care) for e in evidence)
        assert any(e.get("message_id") == str(message) for e in evidence)
        assert any(e.get("booking_id") == str(cancelled) and e["status"] == "cancelled" for e in evidence)
        assert any(e.get("booking_id") == str(prior) and e["source"] == "consultation_summary" for e in evidence)
        assert "010-1234-5678" not in str(memo) and "[전화번호]" in str(memo)
        for actor in (users.get_user(seed.DIRECTOR), users.get_user(seed.TEACHER_OTHER),
                      users.get_user(seed.PARENT), replace(teacher, is_active=False)):
            with pytest.raises(PermissionError):
                prep.private_memo(conn, seed.ORG, actor, bid)
        with monkeypatch.context() as patch:
            patch.setattr(prep.ports, "consult_history", lambda *a: [])
            current = prep.private_memo(conn, seed.ORG, teacher, bid)
            assert any(e.get("booking_id") == str(bid) for e in current["evidence"])
    review = run(seeded_db, "consult_prep", bid)
    assert review["payload"] == {"summary": "상담 준비 · 이전 확정 기록 1건 · 오늘 관찰 0건"}
    for actor in (seed.DIRECTOR, seed.TEACHER_OTHER, seed.PARENT):
        response = db_client.get(URL, headers=auth(actor))
        assert response.status_code == (403 if actor == seed.PARENT else 200), response.text
        assert "채소를 맛봄" not in response.text and str(care) not in response.text
    response = db_client.get(URL, headers=auth(teacher.id))
    assert response.status_code == 200, response.text
    reason = next(row["reason"] for row in response.json()["items"] if row["id"] == str(review["id"]))
    assert all(value in reason for value in ("채소를 맛봄", str(record), str(care), str(message), "17시", "cancelled"))
    with seeded_db.begin() as conn:
        assert "채소를 맛봄" not in str(conn.execute(text("SELECT payload FROM agent_reviews")).all())
        assert "채소를 맛봄" not in str(conn.execute(text("SELECT detail FROM events")).all())
        conn.execute(pii_text('UPDATE daily_records SET deleted_at=now(),body=:pii_empty WHERE id=:id', writes={'pii_empty': 'daily_records.body'}, defaults={'pii_empty': ''}), dict(id=record))
    response = db_client.get(URL, headers=auth(teacher.id))
    assert response.status_code == 200 and "채소를 맛봄" not in response.text
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:id"),
                     dict(room=seed.CLASS_SUN, id=seed.CHILD))
    response = db_client.get(URL, headers=auth(teacher.id))
    assert response.status_code == 200 and str(review["id"]) not in response.text
