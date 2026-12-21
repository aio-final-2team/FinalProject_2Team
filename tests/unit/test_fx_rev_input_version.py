"""[TEST] 입력 판은 안내·교직원 회신과 별개인 마지막 보호자 메시지 ID다."""

import pytest

from app.modules.requests.ports import latest_parent_version


@pytest.mark.parametrize("messages,expected", [
    ([], None),
    ([(2, None), (3, "teacher"), (4, "director")], None),
    ([(1, "parent"), (2, None)], 1),
    ([(1, "parent"), (2, "teacher"), (3, "director")], 1),
    ([(1, "parent"), (2, None), (3, "parent"), (4, None)], 3),
    ([(3, "parent"), (1, "parent"), (4, None)], 3),
])
def test_only_latest_parent_advances_input(messages, expected):
    assert latest_parent_version([dict(id=key, sender_role=role) for key, role in messages]) == expected
