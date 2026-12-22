"""[TEST] 사용자·동의 확인 함수는 mock과 DB가 같은 인자를 받아요. 한쪽만 바뀌면 섞어 쓰는 시험이 500이 돼요."""
from inspect import signature

import pytest

from app.core import users
from app.mock import consents as mock_consents, store
from app.modules.consents import consents


@pytest.mark.parametrize("db,mock,name", [(users, store, name) for name in ("get_user", "classroom_ids_of", "teachers_of", "children_of")]
                         + [(consents, mock_consents, "get")])
def test_mock_and_db_take_the_same_arguments(db, mock, name):
    assert list(signature(getattr(db, name)).parameters) == list(signature(getattr(mock, name)).parameters)
