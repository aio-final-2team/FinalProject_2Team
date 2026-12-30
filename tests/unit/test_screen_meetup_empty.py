"""[TEST] 후보 없는 모임은 저장과 응답을 시작하지 않아요."""
from types import SimpleNamespace
import pytest
from app.core import meetups
from app.core.errors import ApiError


def test_no_slots_cannot_create_or_rsvp():
    user = SimpleNamespace(id='parent', org_id='org')
    body = SimpleNamespace(title='[TEST]', place='[TEST]')
    with pytest.raises(ApiError) as created:
        meetups.new(user, 'class', body, [])
    assert created.value.status == 422
    with pytest.raises(ApiError) as answered:
        meetups.change(dict(organizer_id=user.id, status='open', slots=[]), user, 'rsvp', 'yes')
    assert answered.value.status == 422
