"""[TEST] 전송 직전 우리 반 전체와 교사 결정을 다시 대조해요."""

from uuid import UUID

import pytest
from sqlalchemy import text

from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.test_fx_consent_photos import calls as calls, ready_ids
from tests.integration.api.test_note_activities import suggest
from tests.integration.db.test_class_photos import DAY, OTHER, assign, auth, created, photo_env as photo_env


def complete_roster(mode):
    # 데모 반에 보호자 연결이 없는 두 아이도 이 시험에서만 현행 동의를 갖춰요.
    if mode == "mock":
        for child in store.state().children.values():
            if child.classroom_id == seed.CLASS_STAR and not child.guardian_ids:
                child.guardian_ids = [seed.PARENT]
    else:
        with transaction() as connection:
            connection.execute(text("""
                INSERT INTO child_guardians(org_id,child_id,user_id,relation)
                SELECT org_id,id,:parent,'other' FROM children c WHERE classroom_id=:class
                AND NOT EXISTS (SELECT 1 FROM child_guardians g WHERE g.child_id=c.id)
            """), {"parent": seed.PARENT, "class": seed.CLASS_STAR})


def remove_reference(mode, child):
    if mode == "mock":
        state = store.state()
        state.face_gallery = {k: g for k, g in state.face_gallery.items() if g["child_id"] != child}
    else:
        with transaction() as connection:
            assert connection.execute(text("DELETE FROM face_gallery WHERE child_id=:child"), {"child": child}).rowcount


def remove_consent(mode, guardian, item):
    if mode == "mock":
        store.state().consents.pop((seed.ORG, guardian, item, CONSENT_VERSION))
    else:
        with transaction() as connection:
            assert connection.execute(text("""DELETE FROM user_consents WHERE org_id=:org AND user_id=:guardian
                AND item=:item AND terms_version=:version"""),
                {"org": seed.ORG, "guardian": guardian, "item": item, "version": CONSENT_VERSION}).rowcount == 1


def test_automatic_tags_allowed_only_with_full_class_coverage(photo_env, calls):
    mode, client = photo_env
    complete_roster(mode)
    remove_reference(mode, seed.CHILD_OTHER)  # 다른 반의 빠진 얼굴은 무관해요.
    photo = created(photo_env)
    key = photo["id"]
    assert photo["faces"][0]["child_id"] == str(seed.CHILD) and photo["faces"][0]["decided_by"] is None
    assert suggest(client, auth(), [key], note_date=DAY).status_code == 200
    if mode == "db":
        assert ready_ids() == [UUID(key)]
    remove_reference(mode, OTHER)
    assert suggest(client, auth(), [key], note_date=DAY).json()["skipped_photo_count"] == 1
    if mode == "db":
        assert ready_ids() == []
    assert calls == [[key]]
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    if mode == "db":
        assert ready_ids() == [UUID(key)]
    assert suggest(client, auth(), [key], note_date=DAY).status_code == 200
    assert calls == [[key], [key]]


@pytest.mark.parametrize("item", ["child_face", "ai_processing", "child_info"])
def test_missing_consent_requires_review_and_review_cannot_replace_consent(photo_env, calls, item):
    mode, client = photo_env
    complete_roster(mode)
    remove_consent(mode, seed.PARENT_OTHER, item)
    photo = created(photo_env)
    key = photo["id"]
    assert photo["status"] == "ready" and photo["blur_score"] == 150
    assert photo["faces"][0]["child_id"] == str(seed.CHILD)
    assert suggest(client, auth(), [key], note_date=DAY).json()["skipped_photo_count"] == 1
    assert calls == []
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    assert suggest(client, auth(), [key], note_date=DAY).status_code == 200
    remove_consent(mode, seed.PARENT, item)
    assert suggest(client, auth(), [key], note_date=DAY).json()["skipped_photo_count"] == 1
    assert calls == [[key]]
