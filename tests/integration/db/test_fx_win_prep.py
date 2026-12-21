"""[TEST] 예약 없는 담임 상담 준비는 반과 아이를 다시 확인하고 비공개로 유지한다."""

from dataclasses import replace
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core.pii_fields import pii_text

from app.core import config
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry
from tests.integration.db.test_a_schedule import booked as booked
from tests.integration.db.test_cards import BASE, auth

URL = BASE + "/staff/instructions"


@pytest.fixture
def prep(db_client, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    return dict(work_type="consult_prep", classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD),
                body="[TEST] 오늘 관찰로 면담을 준비해 주세요", client_request_id=str(uuid4()))


def test_no_booking_preparation(prep, db_client, seeded_db):
    teacher = auth(seed.TEACHER)
    with seeded_db.begin() as conn:
        conn.execute(pii_text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,:pii_value,:author)
        """, writes={'pii_value': 'daily_records.body'}, defaults={'pii_value': '[TEST] 색종이로 배를 접었어요'}), dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=datetime.now(KST).date(),
                   author=seed.TEACHER))
    response = db_client.post(URL, headers=teacher, json=prep)
    assert response.status_code == 200, response.text
    key = response.json()["source_id"]
    assert db_client.post(URL, headers=teacher, json=prep).json() == response.json()
    path = f"{URL}/{key}/preparation"
    memo = db_client.get(path, headers=teacher)
    assert memo.status_code == 200 and memo.json()["observations"] == ["[TEST] 색종이로 배를 접었어요"]
    for actor in (seed.DIRECTOR, seed.PARENT, seed.TEACHER_OTHER):
        assert db_client.get(path, headers=auth(actor)).status_code in (403, 404)
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM consultation_bookings"))
        row = conn.execute(pii_json("""
            SELECT d.work_type,r.* FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id
            WHERE d.source_id=:key
        """, reads=('agent_reviews.payload',)), dict(key=key)).one()
        assert (row.work_type, row.role, row.kind) == ("consult_prep", "schedule", "director_report")
        assert row.assignee_id == seed.TEACHER
        assert not row.card_id and "오늘 관찰 1건" in row.payload["summary"] and "색종이" not in str(row.payload)
    action = f"{BASE}/staff/reviews/{row.id}/decisions"
    assert db_client.post(action, headers=teacher, json=dict(action="recheck", version=1)).status_code == 200
    assert entry.run_source("consult_prep", key)
    with seeded_db.begin() as conn:
        assert conn.scalar(text("SELECT status FROM agent_dispatch WHERE id=:id"), dict(id=row.dispatch_id)) == "done"
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews")) == 1
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                     dict(room=seed.CLASS_SUN, child=seed.CHILD))
    assert db_client.get(path, headers=teacher).status_code == 404
    assert not db_client.get(BASE + "/staff/reviews", headers=teacher).json()["items"]


def test_current_homeroom_required(prep, db_client, seeded_db, monkeypatch):
    def send(actor, **changes):
        return db_client.post(URL, headers=auth(actor), json=prep | changes)
    assert send(seed.DIRECTOR).status_code == 403
    assert send(seed.TEACHER_OTHER).status_code == 404
    assert send(seed.TEACHER, child_id=None).status_code == 422
    assert send(seed.TEACHER, child_id=str(seed.CHILD_OTHER)).status_code == 404
    assert send(seed.TEACHER, teacher_id=str(seed.TEACHER)).status_code == 422
    assert send(seed.TEACHER, body="[TEST] 아이가 다쳤어요").status_code == 200
    with seeded_db.begin() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE work_type='consult_prep'"))
        conn.execute(text("UPDATE classroom_staff SET is_homeroom=false WHERE user_id=:id"), dict(id=seed.TEACHER))
    assert send(seed.TEACHER, client_request_id=str(uuid4())).status_code == 404
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert send(seed.TEACHER).status_code == 404


def test_different_visits_and_deleted_observations(prep, db_client, seeded_db):
    teacher = auth(seed.TEACHER)
    first, second = (db_client.post(URL, headers=teacher, json=prep | dict(client_request_id=str(uuid4())))
                     .json()["source_id"] for _ in range(2))
    assert first != second
    path = f"{URL}/{first}/preparation"
    with seeded_db.begin() as conn:
        conn.execute(pii_text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,:pii_value,:author)
        """, writes={'pii_value': 'daily_records.body'}, defaults={'pii_value': '[TEST] 방금 쓴 관찰'}), dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=datetime.now(KST).date(),
                   author=seed.TEACHER))
    assert db_client.get(path, headers=teacher).json()["observations"] == ["[TEST] 방금 쓴 관찰"]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE daily_records SET deleted_at=now()"))
    assert db_client.get(path, headers=teacher).json()["observations"] == []
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE classroom_staff SET is_homeroom=false WHERE user_id=:id"), dict(id=seed.TEACHER))
    assert db_client.get(path, headers=teacher).status_code == 404


def test_cancelled_booking_never_becomes_staff_instruction(prep, seeded_db, db_client, booked):
    from app.modules.consultations import preparation

    bid, teacher = booked
    with seeded_db.begin() as conn:
        preparation.enqueue(conn, seed.ORG, bid)
    assert entry.run_source("consult_prep", bid)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE consultation_bookings SET status='cancelled' WHERE id=:id"), dict(id=bid))
        with pytest.raises(PermissionError):
            preparation.private_memo(conn, seed.ORG, teacher, bid)
    assert db_client.get(f"{URL}/{bid}/preparation", headers=auth(teacher.id)).status_code == 404
    assert not db_client.get(BASE + "/staff/reviews", headers=auth(teacher.id)).json()["items"]
