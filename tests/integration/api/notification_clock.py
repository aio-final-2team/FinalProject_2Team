"""[TEST] 수신자·중복·연결을 보는 시험은 발송 시각 계산을 같은 근무일 오전으로 고정한다."""

from datetime import datetime, timedelta
from itertools import count

import pytest


@pytest.fixture
def notification_daytime(monkeypatch):
    from app.core import schedule
    from app.mock import store
    from app.modules.notifications import notifications as db_notifications

    at = datetime(2026, 12, 17, 10, tzinfo=schedule.KST)
    ticks = count()
    monkeypatch.setattr(store, "now", lambda: at + timedelta(microseconds=next(ticks)))
    # DB의 created_at/now()는 실제 PG 시계다. 발송 정책 입력만 고정하고 실제 정책은 그대로 부른다.
    def daytime(start, *args, **kwargs):
        return schedule.deliver_after(at, *args, **kwargs)

    monkeypatch.setattr(db_notifications, "deliver_after", daytime)
    return at
