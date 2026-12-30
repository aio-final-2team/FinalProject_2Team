"""[TEST] 가린 말을 설명하는 지시는 글을 옮기거나 누구 일인지 읽는 자리에만 가요."""
import json

import pytest

from agents.ask import SITES, About, Door


@pytest.mark.parametrize("site", SITES)
def test_masked_note_goes_only_where_it_was_measured_to_help(site):
    seen = []

    class Model:
        def json(self, system, user):
            seen.append((system, user))
            return {}

    Door(site, About(("바다",)), model=Model()).json("[TEST] 지시", json.dumps({"text": "바다를 그렸어요"}))
    (system, user), = seen
    told = site in {"알림장 쓰기", "알림장 검사", "답 쓰기", "답 검사", "투약·귀가 읽기"}
    assert ("## 가린 말" in system) is told and "바다" not in user
