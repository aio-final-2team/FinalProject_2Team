"""[TEST] 답변 근거와 돌봄 처리의 legacy·A 경계를 검증해요."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import answer
from app.modules.documents.tools import RequestToolbox
from app.modules.requests import care_read
from tests.integration.db.test_cards import auth
from tests.integration.db.test_care_read import BASE, submit


def test_legacy_extra_message_keeps_extracted_relation(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] 할머니가 데리러 가요.")

    class Reader:
        def json(self, system, user):
            response = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                                      json={"body": "[TEST] 조금 늦을게요."})
            assert response.status_code == 201
            return {"pickup_relation": "할머니"}

    assert care_read.read_care(rid, Reader())
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT care_detail->>'pickup_relation' FROM requests WHERE id=:id"),
                           {"id": rid}) == "할머니"


def inquiry(**fields):
    return dict({"org_id": seed.ORG, "classroom_id": seed.CLASS_STAR, "requester_id": seed.PARENT,
                 "child_id": seed.CHILD, "type": "inquiry", "created_at": datetime.now(KST)}, **fields)


def test_legacy_care_includes_other_guardian_of_same_child(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] 할머니가 데리러 가요.")
    req = inquiry(requester_id=seed.PARENT_OTHER)
    day = req["created_at"].date()
    assert not answer.care_request_chunks(req, day)
    with seeded_db.begin() as conn:
        conn.execute(text("""
            INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:parent,'other')
        """), dict(org=seed.ORG, child=seed.CHILD, parent=seed.PARENT_OTHER))
    assert rid in {r["request_id"] for r in answer.care_request_chunks(req, day)}


def add_record(conn, day):
    return conn.scalar(text("""
        INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,author_id,body)
        VALUES (:org,:room,:child,:day,:teacher,'[TEST] 블록 놀이') RETURNING id
    """), dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=day, teacher=seed.TEACHER))


def test_legacy_child_records_allow_day_after_question(seeded_db):
    now = datetime.now(KST)
    with seeded_db.begin() as conn:
        record = add_record(conn, now.date())
    toolbox = RequestToolbox(inquiry(created_at=now - timedelta(days=1)))
    rows = toolbox.call("child_records", {"date": str(now.date())})
    assert [r["record_id"] for r in rows] == [str(record)]
    with pytest.raises(ValueError):
        toolbox.call("child_records", {"date": str(now.date() + timedelta(days=1))})
