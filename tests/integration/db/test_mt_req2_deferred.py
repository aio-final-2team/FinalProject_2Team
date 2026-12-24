"""[TEST] 발송 점검 전부터 미뤄진 알림도 실제로 저장한 건만 센다."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import reminders
from app.modules.notifications.notifications import enqueue
from tests.integration.api.test_consultation_reminders import booking, user

PRIVATE = "[TEST] 알림 비공개 본문"
OPEN = datetime(2026, 12, 4, 9, tzinfo=KST)
BEFORE = OPEN - timedelta(minutes=5)


def check_deferred(conn, parent_notices=1):
    # 다음 예약의 시작 10분 전 알림(consultation_starting)은 미루지 않는 알림이라 여기서 빼요.
    notices = conn.execute(text("SELECT * FROM notifications WHERE kind<>'consultation_starting' ORDER BY deliver_after")).mappings().all()
    assert [(n.recipient_id, n.deliver_after) for n in notices] == [
        *[(seed.PARENT, BEFORE)] * parent_notices, (seed.TEACHER, OPEN)]
    rows = conn.execute(text("SELECT * FROM events WHERE action='notification_deferred'")).mappings().all()
    assert len(rows) == 1
    event = rows[0]
    assert event.request_id is None and event.card_id is None
    assert event.detail["notification_id"] == notices[-1].id and event.detail["attempts"] == 0
    assert event.detail["code"] == "OUTSIDE_WORK_HOURS"
    assert datetime.fromisoformat(event.detail["scheduled_at"]) == BEFORE
    assert datetime.fromisoformat(event.detail["next_attempt_at"]) == OPEN
    assert all(n.body not in str(event) and n.dedupe_key not in str(event) for n in notices)


def test_enqueue_logs_only_new_delayed_notices(seeded_db):
    event = dict(id=101, org_id=seed.ORG, created_at=BEFORE, card_id=None)
    with seeded_db.begin() as conn:
        for recipient in (seed.TEACHER, seed.TEACHER, seed.PARENT):
            enqueue(conn, event, None, recipient, "new_card", PRIVATE)
        check_deferred(conn)


def test_reminder_logs_only_new_delayed_notices(seeded_db):
    ctx = SimpleNamespace(engine=seeded_db)
    first, _ = booking(ctx, OPEN - timedelta(minutes=30))
    booking(ctx, OPEN)
    reminders.report_delay(user(), first, OPEN + timedelta(minutes=15), now=BEFORE)
    assert reminders.sweep_consultation_notifications(BEFORE) == 5  # 담임·다음 보호자·상담 중인 보호자 + 다음 예약 시작 10분 전 2개
    assert reminders.sweep_consultation_notifications(BEFORE) == 0
    with seeded_db.connect() as conn:
        check_deferred(conn, parent_notices=2)


@pytest.mark.parametrize("hour,deferred", [(10, 0), (18, 1)])
def test_deferral_event_follows_the_given_clock_not_the_run_time(seeded_db, hour, deferred):
    # 알림 시각은 인자로 받은 시각만 따라요. 실행 시각(근무 시간 안·밖)에는 상관없어야 해요.
    event = dict(id=102, org_id=seed.ORG, created_at=OPEN.replace(hour=hour), card_id=None)
    with seeded_db.begin() as conn:
        enqueue(conn, event, None, seed.TEACHER, "new_card", PRIVATE)
        rows = conn.execute(text("SELECT * FROM events WHERE action='notification_deferred'")).mappings().all()
    assert len(rows) == deferred
