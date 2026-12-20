"""[TEST] 실제 상담 근거 시험을 KST 자정 전후 시계에서도 실행해요."""

from datetime import datetime

import pytest

from app.core.schedule import KST
from tests.integration.db import test_a_schedule as schedule_tests
from tests.integration.db import test_fx_cns_preparation as preparation_tests

shared_booked = schedule_tests.booked


@pytest.fixture(params=[(0, 5), (23, 50)], ids=["after_midnight", "before_midnight"])
def wall_clock(request, monkeypatch):
    at = datetime.now(KST).replace(hour=request.param[0], minute=request.param[1], second=0, microsecond=0)

    class WallClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at.astimezone(tz) if tz else at.replace(tzinfo=None)

    # 제품·DB 시계는 그대로 두고 예약 픽스처와 시험 입력의 실제 호출 시각만 바꿔요.
    monkeypatch.setattr(schedule_tests, "datetime", WallClock)
    monkeypatch.setattr(preparation_tests, "datetime", WallClock)


@pytest.fixture
def booked(wall_clock, shared_booked):
    return shared_booked


def test_private_evidence_at_midnight(db_client, seeded_db, booked, monkeypatch):
    preparation_tests.test_private_evidence_reaches_only_current_booking_teacher(
        db_client, seeded_db, booked, monkeypatch)
