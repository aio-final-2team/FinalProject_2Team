"""[TEST] 사진 처리·표지·마감은 각 사건을 시작한 경로의 규칙을 따른다."""

from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import text

from agents.photos.faces import Face
from app.core import class_photos as rules, config, media, users
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.mock import seed
from app.modules.photos import class_photos

DAY = date(2026, 11, 30)
OTHER = seed.demo_id("503")


def design(monkeypatch, name):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=name))


@pytest.fixture
def teacher(seeded_db, monkeypatch, tmp_path):
    design(monkeypatch, "legacy")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    return users.get_user(seed.TEACHER)


def upload(teacher):
    data = seed.profile_photo(seed.CHILD).read_bytes()
    photo, = class_photos.create(teacher, seed.CLASS_STAR, DAY, [(data, media.inspect(data), None)])
    return photo["id"]


def analyze(monkeypatch, teacher, pid, *children):
    faces = [Face([i, 0, i + 1, 1], .99, [1.0] * 512) for i in range(len(children))]
    monkeypatch.setattr(rules, "detect", lambda _: (200, faces))
    monkeypatch.setattr(rules, "decide", lambda found, *_: [
        dict(face=f, decision="auto", child_id=c, candidates=[]) for f, c in zip(found, children)])
    class_photos.run(pid)
    photo = next(p for p in class_photos.day(teacher, seed.CLASS_STAR, DAY)["items"] if p["id"] == pid)
    assert photo["status"] == "ready"
    return photo["faces"]


def revoke(user, item):
    with transaction() as conn:
        assert conn.execute(text("""
            DELETE FROM user_consents WHERE user_id=:user AND item=:item AND terms_version=:v
        """), dict(user=user, item=item, v=CONSENT_VERSION)).rowcount == 1


@pytest.mark.parametrize("before_detection", [True, False])
def test_legacy_unrelated_missing_ai_consent(teacher, monkeypatch, before_detection):
    pid = upload(teacher)
    if before_detection:
        revoke(seed.PARENT_OTHER, "ai_processing")
    face, = analyze(monkeypatch, teacher, pid, seed.CHILD)
    if not before_detection:
        revoke(seed.PARENT_OTHER, "ai_processing")
    design(monkeypatch, "a")
    assert class_photos.assign(teacher, pid, face["id"], seed.CHILD)["child_id"] == seed.CHILD
