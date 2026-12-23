"""[TEST] 반 사진의 전송 동의와 원 잠금 밖 흐림 판정을 확인해요."""

import pytest
from sqlalchemy import text

from agents.photos.faces import Face
from app.core import class_photos as rules
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.mock import seed
from tests.integration.db.test_class_photos import VECTORS, created, photo_env as photo_env


@pytest.mark.parametrize("photo_env", ["db"], indirect=True)
@pytest.mark.parametrize("virtual", [True, False])
def test_jev_outside_lock_for_all_class_photos(photo_env, monkeypatch, virtual):
    from agents.photos import jev
    from tests.integration.api.test_fx_consent_roster import complete_roster

    complete_roster("db")
    with transaction() as connection:
        connection.execute(text("UPDATE organizations SET is_virtual=:virtual WHERE id=:id"),
                           {"virtual": virtual, "id": seed.ORG})
    unlocked = []

    def probability(data):
        with transaction() as other:
            unlocked.append(other.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0))"),
                                         {"key": f"photos:{seed.ORG}"}))
        return 0.6

    monkeypatch.setattr(jev, "blur_probability", probability)
    monkeypatch.setattr(rules.quality, "blur_score", lambda data: 150)
    photo = created(photo_env)
    assert photo["status"] == "blurry"
    assert photo["blur_score"] == 150
    assert unlocked == [True]


@pytest.mark.parametrize("photo_env", ["db"], indirect=True)
@pytest.mark.parametrize("reason", ["unknown", "no_consent"])
def test_jev_skips_photos_with_an_unverified_face(photo_env, monkeypatch, reason):
    from agents.photos import jev

    calls = []
    monkeypatch.setattr(jev, "blur_probability", lambda data: calls.append(True) or 0.9)
    monkeypatch.setattr(rules.quality, "blur_score", lambda data: 150)
    if reason == "unknown":
        monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[9])])
    else:
        with transaction() as connection:
            connection.execute(text("""DELETE FROM user_consents
                WHERE org_id=:org AND user_id=:user AND item='ai_processing' AND terms_version=:version"""),
                {"org": seed.ORG, "user": seed.PARENT, "version": CONSENT_VERSION})
    photo = created(photo_env)
    assert photo["faces"][0]["child_id"] == (None if reason == "unknown" else str(seed.CHILD))
    assert photo["status"] == "ready" and photo["blur_score"] == 150
    assert calls == []
