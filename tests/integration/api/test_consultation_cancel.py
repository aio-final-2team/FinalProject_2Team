"""확정한 상담의 취소·다시 잡기를 모의·DB 두 모드에서 확인해요."""

from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err
from tests.integration.api import test_consultations as flow
from tests.integration.api.test_requests import notices

book, choose, prepare = flow.book, flow.choose, flow.prepare
consultation_backend = flow.consultation_backend

REASON = "[TEST] 선생님 사정이 생겼어요"


@pytest.fixture(autouse=True)
def cancel_backend(consultation_backend, monkeypatch):
    if consultation_backend == "db":
        from app.modules.consultations import cancellation
    else:
        from app.mock import consultation_cancellation as cancellation
    monkeypatch.setattr(backend, "consultation_cancellation", cancellation)


def confirmed(client, parent, teacher, version=1, cid=None, rid=None):
    if rid is None:
        rid, cid, slots = prepare(client, parent, teacher)
    else:
        slots = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    response = book(client, teacher, cid, slots[0], version=version)
    assert response.status_code == 200, response.text
    return rid, cid, response.json()["booking"]["id"], slots


def cancel(client, user, bid, reason=REASON, **extra):
    return client.post(f"{BASE}/consultations/{bid}/cancel", headers=user, json={"reason": reason, **extra})


def kinds(mode, rid, since):
    return [(n["kind"], str(n["recipient_id"])) for n in notices(mode, rid) if n["id"] > since]


def last_id(mode, rid):
    return max([n["id"] for n in notices(mode, rid)], default=0)


def view(client, user, rid):
    response = client.get(f"{BASE}/requests/{rid}", headers=user)
    assert response.status_code == 200, response.text
    return response.json()


def listed(client, user, rid):
    items = client.get(f"{BASE}/requests", headers=user, params={"size": 100}).json()["items"]
    return next(item for item in items if item["id"] == rid)


def start_now(mode, bid):
    start = datetime.now(KST) - timedelta(minutes=5)
    if mode == "mock":
        store.state().bookings[UUID(bid)].period = {"start": start, "end": start + timedelta(minutes=30)}
        return
    with transaction() as connection:
        connection.execute(text("UPDATE consultation_bookings SET period=tstzrange(:s,:e,'[)') WHERE id=:id"),
                           {"s": start, "e": start + timedelta(minutes=30), "id": bid})


def test_teacher_cancel_shows_label_history_and_one_notice(client, parent, teacher, consultation_backend):
    rid, _, bid, slots = confirmed(client, parent, teacher)
    since = last_id(consultation_backend, rid)
    result = cancel(client, teacher, bid, f"  {REASON}  ")
    assert result.status_code == 200, result.text
    assert result.json() == {"booking": {"id": bid, "status": "cancelled"},
                             "request": {"id": rid, "status": "rejected", "status_label": "상담 취소됨"}}
    for user, who in ((parent, "보호자"), (teacher, "교직원")):
        saved = view(client, user, rid)
        assert saved["request"]["status_label"] == "상담 취소됨", who
        assert saved["timeline"][-1]["label"] == "상담 취소됨" and saved["consultation"]["booking"] is None
        assert listed(client, user, rid)["status_label"] == "상담 취소됨", who
    (item,) = view(client, parent, rid)["consultation"]["cancellations"]
    assert (item["reason"], item["cancelled_by"], item["rescheduled"], item["mode"]) == (REASON, "teacher", False, "in_person")
    assert item["booking_id"] == bid and item["period"]["start"] == slots[0]["period"]["start"]
    assert kinds(consultation_backend, rid, since) == [("consultation_cancelled", str(seed.PARENT))]
    sent = [n for n in notices(consultation_backend, rid) if n["kind"] == "consultation_cancelled"][0]
    assert str(sent["request_id"]) == rid and REASON in sent["body"] and sent["title"] == "상담이 취소됐어요"
    booked = [n["status"] for n in notices(consultation_backend, rid) if n["kind"] == "consultation_booked"]
    assert booked == ["held"]
    err(cancel(client, teacher, bid), 409, "INVALID_TRANSITION")
    err(client.patch(f"{BASE}/consultations/{bid}/mode", headers=teacher, json={"mode": "in_person"}), 409, "INVALID_TRANSITION")
    err(client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 추가"}), 409, "INVALID_TRANSITION")


def test_reason_length_and_permissions_leave_booking_confirmed(client, parent, parent_other, teacher, teacher_other,
                                                               director, consultation_backend):
    rid, _, bid, _ = confirmed(client, parent, teacher)
    since = last_id(consultation_backend, rid)
    for reason in ("1234", " 1234 ", "가" * 301, "     "):
        err(cancel(client, teacher, bid, reason), 422, "VALIDATION_FAILED")
    err(client.post(f"{BASE}/consultations/{bid}/cancel", headers=teacher, json={}), 422, "VALIDATION_FAILED")
    err(cancel(client, parent_other, bid), 403, "FORBIDDEN_ROLE")
    err(cancel(client, teacher_other, bid), 404, "NOT_FOUND")
    err(cancel(client, director, bid), 403, "FORBIDDEN_ROLE")
    assert view(client, parent, rid)["consultation"]["booking"]["id"] == bid
    assert kinds(consultation_backend, rid, since) == []


def test_started_booking_cannot_be_cancelled(client, parent, teacher, consultation_backend):
    rid, _, bid, _ = confirmed(client, parent, teacher)
    start_now(consultation_backend, bid)
    err(cancel(client, teacher, bid), 409, "INVALID_TRANSITION")
    assert view(client, parent, rid)["request"]["status"] == "sent_or_booked"


def test_parent_cancel_notifies_the_teacher_once(client, parent, teacher, consultation_backend):
    rid, _, bid, _ = confirmed(client, parent, teacher)
    since = last_id(consultation_backend, rid)
    result = cancel(client, parent, bid, "가나다라마")
    assert result.status_code == 200, result.text
    assert kinds(consultation_backend, rid, since) == [("consultation_cancelled", str(seed.TEACHER))]
    (item,) = view(client, teacher, rid)["consultation"]["cancellations"]
    assert item["cancelled_by"] == "parent" and listed(client, parent, rid)["status_label"] == "상담 취소됨"


def test_cancelled_time_can_be_confirmed_for_another_request(client, parent, teacher):
    _, _, bid, slots = confirmed(client, parent, teacher)
    assert cancel(client, teacher, bid).status_code == 200
    rid, cid, fresh = prepare(client, parent, teacher)
    same = next(s for s in fresh if s["period"]["start"] == slots[0]["period"]["start"])
    assert choose(client, parent, rid, [same]).status_code == 200
    assert book(client, teacher, cid, same).status_code == 200


def make_booking(mode, start, *, expected_end=None, recording=None):
    """슬롯 없이 예약만 있는 상담을 직접 만들어요(앞 상담 지연·녹음 시험용)."""
    from uuid import uuid4
    from app.mock.records import Booking
    bid, rid, end = uuid4(), uuid4(), start + timedelta(minutes=30)
    if mode == "mock":
        state = store.state()
        state.requests[rid] = store.Request(rid, seed.ORG, seed.CLASS_STAR, seed.CHILD, seed.PARENT, str(rid),
                                           "consultation", "[TEST] 상담", status="sent_or_booked", assignee_id=seed.TEACHER)
        state.bookings[bid] = Booking(bid, seed.ORG, rid, None, seed.TEACHER, next(iter(state.rooms)),
                                     {"start": start, "end": end}, seed.TEACHER, expected_end_at=expected_end,
                                     recording_started_at=recording)
        return str(bid), str(rid)
    with transaction() as c:
        c.execute(text("""
            INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,body,status,assignee_id)
            VALUES (:id,:org,:class,:child,:parent,:key,'consultation','[TEST] 상담','sent_or_booked',:teacher)
        """), {"id": rid, "org": seed.ORG, "class": seed.CLASS_STAR, "child": seed.CHILD, "parent": seed.PARENT,
               "key": str(rid), "teacher": seed.TEACHER})
        c.execute(text("""
            INSERT INTO consultation_bookings(id,org_id,request_id,teacher_id,room_id,period,confirmed_by,expected_end_at,
                                              recording_started_at)
            VALUES (:id,:org,:rid,:teacher,(SELECT id FROM rooms WHERE org_id=:org LIMIT 1),tstzrange(:s,:e,'[)'),
                    :teacher,:exp,:rec)
        """), {"id": bid, "org": seed.ORG, "rid": rid, "teacher": seed.TEACHER, "s": start, "e": end,
               "exp": expected_end, "rec": recording})
    return str(bid), str(rid)


def test_delayed_start_can_still_be_cancelled_but_recording_cannot(client, teacher, consultation_backend):
    now = datetime.now(KST)
    make_booking(consultation_backend, now - timedelta(minutes=40), expected_end=now + timedelta(minutes=20))
    bid, _ = make_booking(consultation_backend, now - timedelta(minutes=10), recording=now)
    err(cancel(client, teacher, bid), 409, "INVALID_TRANSITION")  # 녹음을 시작한 상담
    if consultation_backend == "mock":
        store.state().bookings[UUID(bid)].recording_started_at = None
    else:
        with transaction() as c:
            c.execute(text("UPDATE consultation_bookings SET recording_started_at=NULL WHERE id=:id"), {"id": bid})
    assert cancel(client, teacher, bid).status_code == 200  # 예정 시각은 지났지만 앞 상담 때문에 아직 못 들어간 상담
