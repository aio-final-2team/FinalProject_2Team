"""[제안] 일정 조회는 모델·검색 호출 없이 저장된 날짜 사실만 읽어요."""

from datetime import date

import pytest

from app.core import users
from app.mock import seed
from app.modules.documents import calendar, embedding


@pytest.mark.parametrize("day,closed", [(date(2025, 1, 1), [date(2025, 1, 1)]), (date(2025, 1, 2), [])])
def test_calendar_empty_database_does_not_call_embedding(seeded_db, monkeypatch, day, closed):
    def unexpected(*args, **kwargs):
        raise AssertionError("[TEST] 일정 조회에서 임베딩을 호출했어요")

    monkeypatch.setattr(embedding, "embed", unexpected)
    # 저장된 일정이 없어도 신정은 달력상 쉬는 날이에요. 다음 평일에는 빈 달력을 유지해요.
    assert calendar.listing(users.get_user(seed.PARENT), day, day) == {
        "items": [], "closed_days": closed, "checking": []}
