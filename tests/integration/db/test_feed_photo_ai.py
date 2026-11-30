"""[TEST] 피드의 자동 표시·보호자 확인·가린 파일을 두 저장 방식에서 확인해요."""

from uuid import UUID, uuid4

import numpy as np
import pytest
from sqlalchemy import text

from agents.photos.faces import Face
from app import backend
from app.core import class_photos as rules
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.db import test_class_photos as photo_tests
from tests.integration.db.test_class_photos import auth, gallery, PHOTO, VECTORS, OTHER

photo_env = photo_tests.photo_env

BASE = "/api/v1"
ROOT = f"{BASE}/classrooms/{seed.CLASS_STAR}"


@pytest.fixture
def feed_env(photo_env, monkeypatch):
    if photo_env[0] == "mock":
        from app.mock import feed, notifications
    else:
        from app.modules.feed import feed
        from app.modules.notifications import notifications
    monkeypatch.setattr(backend, "feed", feed)
    monkeypatch.setattr(backend, "notifications", notifications)
    return photo_env


def upload(env, tags=None, count=1, root=ROOT):
    import json
    response = env[1].post(root + "/posts", headers=auth(seed.PARENT),
        data={"body": "[TEST] 피드 사진", "child_ids": json.dumps([[str(c) for c in (tags or [])]] * count)},
        files=[("files", ("[TEST].jpg", PHOTO, "image/jpeg")) for _ in range(count)])
    assert response.status_code == 201, response.text
    return response.json()["post"]["photos"]


def review(env, photo, actor=seed.PARENT):
    return env[1].get(f"{BASE}/photos/{photo['id']}/faces", headers=auth(actor))


def decide(env, photo, face, confirmed=True, actor=seed.PARENT):
    return env[1].patch(f"{BASE}/photos/{photo['id']}/faces/{face}", headers=auth(actor), json={"confirmed": confirmed})


def ambiguous(monkeypatch):
    embedding = .35 * VECTORS[0] + .3 * VECTORS[1] + np.sqrt(1 - .35**2 - .3**2) * VECTORS[3]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, embedding)])


def test_feed_photo_auto_tags_groups_blur_and_manual_priority(feed_env, monkeypatch):
    monkeypatch.setattr(rules.quality, "blur_score", lambda data: 80)
    photos = upload(feed_env, count=2)
    assert all(p["blurry"] for p in photos)
    assert photos[0]["similar_photo_ids"] == [photos[1]["id"]]
    assert photos[1]["similar_photo_ids"] == [photos[0]["id"]]
    own = feed_env[1].get(ROOT + "/albums", params={"child_id": str(seed.CHILD)}, headers=auth(seed.PARENT)).json()
    assert {p["id"] for p in photos} <= {p["id"] for p in own["items"]}
    manual = upload(feed_env, tags=[OTHER])[0]
    own = feed_env[1].get(ROOT + "/albums", params={"child_id": str(seed.CHILD)}, headers=auth(seed.PARENT)).json()
    assert manual["id"] not in {p["id"] for p in own["items"]}
    other = feed_env[1].get(ROOT + "/albums", params={"child_id": str(OTHER)}, headers=auth(seed.PARENT_OTHER)).json()
    assert manual["id"] in {p["id"] for p in other["items"]}
    assert not any(key in photos[0] for key in ("faces", "embedding", "candidates", "storage_path"))


def test_feed_photo_ambiguous_notice_confirmation_learns_once(feed_env, monkeypatch):
    ambiguous(monkeypatch)
    photo = upload(feed_env)[0]
    pending = review(feed_env, photo).json()
    assert len(pending) == 1 and pending[0]["child_id"] == str(seed.CHILD)
    assert review(feed_env, photo, seed.PARENT_OTHER).json() == []
    notices = feed_env[1].get(BASE + "/notifications", headers=auth(seed.PARENT)).json()["items"]
    notice = next(n for n in notices if n["kind"] == "photo_face_candidate")
    assert notice["title"] == "혹시 우리 아이인가요?"
    assert (notice["subject_type"], notice["subject_id"]) == ("feed_photo", photo["id"])
    before = len(gallery(feed_env))
    assert decide(feed_env, photo, pending[0]["face_id"]).status_code == 200
    assert len(gallery(feed_env)) == before + 1
    assert review(feed_env, upload(feed_env)[0]).json() == []
    assert decide(feed_env, photo, pending[0]["face_id"]).status_code == 403
    assert len(gallery(feed_env)) == before + 1
    assert feed_env[1].get(photo["file_url"], headers=auth(seed.PARENT)).content == PHOTO


def test_feed_photo_rejection_excludes_candidate_and_notifies_next_family(feed_env, monkeypatch):
    ambiguous(monkeypatch)
    photo = upload(feed_env)[0]
    face = review(feed_env, photo).json()[0]["face_id"]
    before = len(gallery(feed_env))
    assert decide(feed_env, photo, face, False).status_code == 200
    assert review(feed_env, photo).json() == []
    next_candidate = review(feed_env, photo, seed.PARENT_OTHER).json()
    assert next_candidate[0]["child_id"] == str(OTHER)
    assert decide(feed_env, photo, face).status_code == 403
    assert len(gallery(feed_env)) == before
    notices = feed_env[1].get(BASE + "/notifications", headers=auth(seed.PARENT_OTHER)).json()["items"]
    assert any(n["kind"] == "photo_face_candidate" and n["subject_id"] == photo["id"] for n in notices)
    before_other = len(gallery(feed_env, OTHER))
    assert decide(feed_env, photo, face, actor=seed.PARENT_OTHER).status_code == 200
    assert len(gallery(feed_env, OTHER)) == before_other + 1


def test_feed_photo_masks_other_family_and_unknown_with_current_scope(feed_env, monkeypatch):
    boxes = [[10, 10, 100, 100], [150, 10, 260, 100], [10, 170, 120, 280]]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face(b, .99, VECTORS[i]) for i, b in zip((0, 1, 3), boxes)])
    photo = upload(feed_env)[0]
    client = feed_env[1]
    assert client.patch(f"{BASE}/children/{OTHER}/photo-scope", headers=auth(seed.PARENT_OTHER),
                        json={"photo_scope": "family"}).status_code == 200
    from app.api.routes import feed as route
    mask, calls = route.mask_faces, []
    def capture(data, hidden):
        calls.append(hidden)
        return mask(data, hidden)
    monkeypatch.setattr(route, "mask_faces", capture)
    response = client.get(photo["file_url"], headers=auth(seed.PARENT))
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    assert response.content != PHOTO and {tuple(b) for b in calls[-1]} == {tuple(b) for b in boxes[1:]}
    assert response.headers["cache-control"] == "private, no-store"
    client.patch(f"{BASE}/children/{OTHER}/photo-scope", headers=auth(seed.PARENT_OTHER), json={"photo_scope": "class"})
    client.get(photo["file_url"], headers=auth(seed.PARENT))
    assert calls[-1] == [boxes[2]]


def test_feed_photo_confirmation_checks_role_consent_class_and_resource(feed_env, monkeypatch):
    ambiguous(monkeypatch)
    photo = upload(feed_env)[0]
    face = review(feed_env, photo).json()[0]["face_id"]
    assert decide(feed_env, photo, face, actor=seed.TEACHER).status_code == 403
    assert decide(feed_env, photo, face, actor=seed.PARENT_OTHER).status_code == 403
    assert decide(feed_env, {"id": str(uuid4())}, face).status_code == 404
    assert decide(feed_env, photo, str(uuid4())).status_code == 404
    foreign = uuid4()
    if feed_env[0] == "mock":
        store.state().users[foreign] = store.User(foreign, foreign, "parent", "[TEST] 외부", "unused", "[TEST] 외부")
    else:
        with transaction() as connection:
            connection.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] 외부')"), {"id": foreign})
            connection.execute(text("INSERT INTO users(id,org_id,role,login_id,display_name,password_hash) "
                "VALUES (:id,:id,'parent',:login,'[TEST] 외부','unused')"), {"id": foreign, "login": str(foreign)})
    assert review(feed_env, photo, foreign).status_code == 404
    assert decide(feed_env, photo, face, actor=foreign).status_code == 404
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[2])])
    other_class = upload(feed_env, root=f"{BASE}/organizations/{seed.ORG}")[0]
    assert review(feed_env, other_class).json() == []
    assert feed_env[1].get(other_class["file_url"], headers=auth(seed.PARENT)).content != PHOTO
    if feed_env[0] == "mock":
        store.state().consents.pop((seed.ORG, seed.PARENT, "child_face", CONSENT_VERSION))
    else:
        with transaction() as connection:
            connection.execute(text("DELETE FROM user_consents WHERE user_id=:id AND item='child_face'"), {"id": seed.PARENT})
    assert review(feed_env, photo).json() == []
    assert decide(feed_env, photo, face).status_code == 403


def test_feed_photo_withdraw_removes_confirmed_gallery_tag_and_face_data(feed_env, monkeypatch):
    ambiguous(monkeypatch)
    photo = upload(feed_env, tags=[OTHER])[0]
    face = review(feed_env, photo).json()[0]["face_id"]
    assert decide(feed_env, photo, face).status_code == 200
    if feed_env[0] == "mock":
        backend.class_photos.withdraw(seed.CHILD)
        stored = store.state().feed_photos[UUID(photo["id"])]
        assert seed.CHILD not in stored["child_ids"]
        assert all(f["child_id"] != seed.CHILD and f["embedding"] is None for f in stored["faces"])
    else:
        from app.maintenance.withdraw_child import withdraw
        withdraw(seed.CHILD, apply=True)
        with transaction() as connection:
            assert connection.scalar(text("SELECT count(*) FROM feed_photo_children WHERE photo_id=:id AND child_id=:child"),
                                     {"id": UUID(photo["id"]), "child": seed.CHILD}) == 0
            assert connection.scalar(text("SELECT embedding IS NULL FROM class_photo_faces WHERE id=:id"), {"id": UUID(face)})
    assert not gallery(feed_env)
    assert review(feed_env, photo, seed.PARENT_OTHER).json() == []
