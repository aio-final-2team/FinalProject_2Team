"""[TEST] 업로드 때 Jev에 보낼 수 있는 사진과 서버에서만 처리할 사진을 구분해요."""

import pytest
from sqlalchemy import text

from agents.photos import jev
from app.core import class_photos as rules
from app.core.db import transaction
from app.mock import seed
from tests.integration.api.test_fx_consent_roster import complete_roster, remove_consent, remove_reference
from tests.integration.db.test_class_photos import OTHER, created, photo_env as photo_env

pytestmark = pytest.mark.parametrize("photo_env", ["db"], indirect=True)


@pytest.fixture
def jev_calls(photo_env, monkeypatch):
    complete_roster("db")
    calls = []

    def probability(data):
        with transaction() as connection:
            calls.append(connection.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0))"),
                                           {"key": f"photos:{seed.ORG}"}))
        return 0.6

    monkeypatch.setattr(jev, "blur_probability", probability)
    monkeypatch.setattr(rules.quality, "blur_score", lambda data: 150)
    return calls


@pytest.mark.parametrize("virtual", [True, False])
def test_jev_outside_lock_with_complete_class(photo_env, jev_calls, virtual):
    with transaction() as connection:
        connection.execute(text("UPDATE organizations SET is_virtual=:virtual WHERE id=:id"),
                           {"virtual": virtual, "id": seed.ORG})
    remove_reference("db", seed.CHILD_OTHER)  # 다른 반 기준 얼굴은 필요 없어요.
    photo = created(photo_env)
    assert photo["faces"][0]["child_id"] == str(seed.CHILD)
    assert jev_calls == [True]
    assert photo["status"] == "blurry" and photo["blur_score"] == 150


@pytest.mark.parametrize("missing", ["reference", "child_face", "ai_processing", "child_info"])
def test_jev_keeps_server_result_if_another_child_is_missing(photo_env, jev_calls, missing):
    if missing == "reference":
        remove_reference("db", OTHER)
    else:
        remove_consent("db", seed.PARENT_OTHER, missing)
    photo = created(photo_env)
    assert photo["faces"][0]["child_id"] == str(seed.CHILD)
    assert jev_calls == []
    assert photo["status"] == "ready" and photo["blur_score"] == 150


def test_jev_skips_empty_photo_even_with_complete_class(photo_env, jev_calls, monkeypatch):
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    photo = created(photo_env)
    assert photo["faces"] == [] and jev_calls == []
    assert photo["status"] == "ready" and photo["blur_score"] == 150
