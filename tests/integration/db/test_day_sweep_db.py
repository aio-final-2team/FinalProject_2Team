"""[TEST] 선생님 하루 화면 훑기를 임시 PostgreSQL의 시드 자료로 한 번 더 한다(모의 자료와 모양이 다른 곳을 찾는다)."""

import pytest

from tests.integration.api.test_day_sweep import test_every_day_screen_opens_without_server_rejections as sweep
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.fixture
def client(db_client):
    return db_client


test_every_day_screen_opens_without_server_rejections_on_db = sweep
