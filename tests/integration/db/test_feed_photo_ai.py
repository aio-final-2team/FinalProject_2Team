"""[TEST] 피드의 자동 표시·보호자 확인·원본 파일을 두 저장 방식에서 확인해요."""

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


def upload(env, tags=None, count=1, root=ROOT, data=PHOTO):
    import json
    response = env[1].post(root + "/posts", headers=auth(seed.PARENT),
        data={"body": "[TEST] 피드 사진", "child_ids": json.dumps([[str(c) for c in (tags or [])]] * count)},
        files=[("files", ("[TEST].jpg", data, "image/jpeg")) for _ in range(count)])
    assert response.status_code == 201, response.text
    return response.json()["post"]["photos"]


def review(env, photo, actor=seed.PARENT):
    return env[1].get(f"{BASE}/photos/{photo['id']}/faces", headers=auth(actor))


def decide(env, photo, face, confirmed=True, actor=seed.PARENT):
    return env[1].patch(f"{BASE}/photos/{photo['id']}/faces/{face}", headers=auth(actor), json={"confirmed": confirmed})


def ambiguous(monkeypatch):
    embedding = .35 * VECTORS[0] + .3 * VECTORS[1] + np.sqrt(1 - .35**2 - .3**2) * VECTORS[3]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, embedding)])


def enrollment_only(env):
    if env[0] == "mock":
        for row in gallery(env):
            store.state().face_gallery.pop(row["id"])
        key = uuid4()
        store.state().face_gallery[key] = dict(id=key, org_id=seed.ORG, child_id=seed.CHILD,
            source="enrollment", source_face_id=None, embedding=rules.pack(VECTORS[0]))
    else:
        with transaction() as connection:
            connection.execute(text("DELETE FROM face_gallery WHERE child_id=:child"), {"child": seed.CHILD})
            connection.execute(text("""INSERT INTO face_gallery(org_id,child_id,source,embedding)
                VALUES (:org,:child,'enrollment',:emb)"""),
                {"org": seed.ORG, "child": seed.CHILD, "emb": rules.pack(VECTORS[0])})
    assert {row["source"] for row in gallery(env)} == {"enrollment"}


@pytest.mark.parametrize("similarity", [1., .35], ids=["auto", "candidate"])
def test_feed_photo_enrollment_never_tags_or_notifies(feed_env, monkeypatch, similarity):
    enrollment_only(feed_env)
    embedding = similarity * VECTORS[0] + np.sqrt(1 - similarity**2) * VECTORS[3]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, embedding)])
    photo = upload(feed_env)[0]
    rows = face_rows(feed_env, photo["id"])
    assert len(rows) == 1
    assert rows[0]["child_id"] is None
    assert rows[0]["decision"] == "unknown" and rows[0]["candidates"] == []
    assert rows[0]["embedding"] is None
    album = feed_env[1].get(ROOT + "/albums", params={"child_id": str(seed.CHILD)},
                           headers=auth(seed.PARENT)).json()
    assert photo["id"] not in {p["id"] for p in album["items"]}
    assert review(feed_env, photo).json() == []
    notices = feed_env[1].get(BASE + "/notifications", headers=auth(seed.PARENT)).json()["items"]
    assert not any(n["kind"] == "photo_face_candidate" and n["subject_id"] == photo["id"] for n in notices)


def test_class_photo_enrollment_still_tags_before_teacher_publish(feed_env):
    enrollment_only(feed_env)
    photo = photo_tests.created(feed_env)
    assert photo["faces"][0]["decision"] == "auto"
    assert photo["faces"][0]["child_id"] == str(seed.CHILD)
    assert feed_env[1].get(BASE + "/class-photos", headers=auth(seed.PARENT)).json() == {"items": []}
    # 반 전원의 기준 얼굴이 모이기 전에는 자동 표시를 담임이 확인해야 공개돼요. 보호자가 등록한 얼굴도 기준 얼굴이에요.
    blocked = photo_tests.publish(feed_env, [photo["id"]])
    assert blocked.status_code == 409
    assert [f["reason"] for f in blocked.json()["error"]["details"]["faces"]] == ["FACE_AUTO_UNCERTAIN"]
    assert photo_tests.assign(feed_env, photo, seed.CHILD).status_code == 200
    assert photo_tests.publish(feed_env, [photo["id"]]).status_code == 200
    assert feed_env[1].get(photo["file_url"], headers=auth(seed.PARENT)).status_code == 200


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
    assert face_rows(feed_env, photo["id"])[0]["embedding"] is None
    assert review(feed_env, photo, seed.PARENT_OTHER).json() == []
    notices = feed_env[1].get(BASE + "/notifications", headers=auth(seed.PARENT)).json()["items"]
    notice = next(n for n in notices if n["kind"] == "photo_face_candidate")
    assert notice["title"] == "혹시 우리 아이인가요?"
    assert (notice["subject_type"], notice["subject_id"]) == ("feed_photo", photo["id"])
    response = feed_env[1].get(photo["file_url"], headers=auth(seed.PARENT))
    assert response.status_code == 200 and response.content == PHOTO
    before = len(gallery(feed_env))
    assert decide(feed_env, photo, pending[0]["face_id"]).status_code == 200
    assert len(gallery(feed_env)) == before + 1
    assert face_rows(feed_env, photo["id"])[0]["embedding"] is not None
    assert review(feed_env, upload(feed_env)[0]).json() == []
    assert decide(feed_env, photo, pending[0]["face_id"]).status_code == 403
    assert len(gallery(feed_env)) == before + 1
    assert feed_env[1].get(photo["file_url"], headers=auth(seed.PARENT)).content == PHOTO


def test_feed_photo_missing_face_cannot_be_learned_but_can_be_rejected(feed_env, monkeypatch):
    ambiguous(monkeypatch)
    photo = upload(feed_env)[0]
    face = review(feed_env, photo).json()[0]["face_id"]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    assert decide(feed_env, photo, face).status_code == 409
    assert not any(g["source_face_id"] == UUID(face) for g in gallery(feed_env))
    assert decide(feed_env, photo, face, False).status_code == 200
    assert face_rows(feed_env, photo["id"])[0]["embedding"] is None


def test_feed_photo_rejection_excludes_candidate_and_notifies_next_family(feed_env, monkeypatch):
    ambiguous(monkeypatch)
    photo = upload(feed_env)[0]
    face = review(feed_env, photo).json()[0]["face_id"]
    before = len(gallery(feed_env))
    assert decide(feed_env, photo, face, False).status_code == 200
    assert review(feed_env, photo).json() == []
    next_candidate = review(feed_env, photo, seed.PARENT_OTHER).json()
    assert next_candidate[0]["child_id"] == str(OTHER)
    response = feed_env[1].get(photo["file_url"], headers=auth(seed.PARENT_OTHER))
    assert response.status_code == 200 and response.content == PHOTO
    assert decide(feed_env, photo, face).status_code == 403
    assert len(gallery(feed_env)) == before
    notices = feed_env[1].get(BASE + "/notifications", headers=auth(seed.PARENT_OTHER)).json()["items"]
    assert any(n["kind"] == "photo_face_candidate" and n["subject_id"] == photo["id"] for n in notices)
    before_other = len(gallery(feed_env, OTHER))
    assert decide(feed_env, photo, face, actor=seed.PARENT_OTHER).status_code == 200
    assert len(gallery(feed_env, OTHER)) == before_other + 1


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_feed_photo_returns_original_with_other_family_and_unknown(feed_env, monkeypatch, kind):
    data = photo_tests.encoded_photo(kind)
    boxes = [[10, 10, 100, 100], [150, 10, 260, 100], [10, 170, 120, 280]]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face(b, .99, VECTORS[i]) for i, b in zip((0, 1, 3), boxes)])
    photo = upload(feed_env, data=data)[0]
    client = feed_env[1]
    for actor in (seed.PARENT, seed.PARENT_OTHER):
        response = client.get(photo["file_url"], headers=auth(actor))
        assert response.status_code == 200 and response.content == data
        assert response.headers["content-type"] == f"image/{kind.lower()}"
        assert int(response.headers["content-length"]) == len(data)
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-disposition"] == "inline"
    assert client.get(photo["file_url"], headers=auth(seed.PARENT)).content == data
    assert client.get(photo["file_url"], headers=auth(seed.TEACHER)).status_code == 403
    assert client.get(photo["file_url"]).status_code == 401
    # 원 칸의 자동 태그도 같은 반 규칙을 따라요. 얼굴 행이 있다고 건너뛰지 않아요.
    org = f"{BASE}/organizations/{seed.ORG}"
    photo = upload(feed_env, root=org, data=data)[0]
    for actor in (seed.PARENT, seed.PARENT_OTHER, seed.TEACHER, seed.DIRECTOR):
        assert client.get(photo["file_url"], headers=auth(actor)).content == data
    if feed_env[0] == "mock":
        store.state().children[OTHER].guardian_ids = []
    else:
        with transaction() as connection:
            connection.execute(text("DELETE FROM child_guardians WHERE child_id=:id"), {"id": OTHER})
    # 다른 반 자녀만 남은 보호자는 글은 보지만 사진·확인 목록은 볼 수 없어요.
    viewer = auth(seed.PARENT_OTHER)
    assert client.get(f"{BASE}/posts/{photo['post_id']}", headers=viewer).json()["post"]["photos"] == []
    assert photo["id"] not in {p["id"] for p in client.get(org + "/albums", headers=viewer).json()["items"]}
    assert client.get(photo["file_url"], headers=viewer).status_code == 404
    assert review(feed_env, photo, seed.PARENT_OTHER).status_code == 404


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
    assert feed_env[1].get(other_class["file_url"], headers=auth(seed.PARENT)).content == PHOTO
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


def face_rows(env, photo_id):
    if env[0] == "mock":
        return [f for f in store.state().class_photo_faces.values() if f.get("feed_photo_id") == UUID(photo_id)]
    with transaction() as connection:
        return [dict(f) for f in connection.execute(text("SELECT * FROM class_photo_faces WHERE feed_photo_id=:id"),
                                                    {"id": UUID(photo_id)}).mappings()]


def test_feed_photo_unknown_face_keeps_no_embedding(feed_env, monkeypatch):
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[9])])
    rows = face_rows(feed_env, upload(feed_env)[0]["id"])
    assert len(rows) == 1 and rows[0]["child_id"] is None and rows[0]["embedding"] is None


def test_feed_post_delete_erases_body_photo_rows_and_face_data(feed_env, monkeypatch):
    ambiguous(monkeypatch)
    photo = upload(feed_env)[0]
    face = review(feed_env, photo).json()[0]["face_id"]
    assert decide(feed_env, photo, face).status_code == 200  # 보호자가 확인한 얼굴은 학습 자료에도 들어간다

    def learned():
        return [g for g in gallery(feed_env) if g["source_face_id"] == UUID(face)]

    assert learned() and face_rows(feed_env, photo["id"])
    post_id = UUID(photo["post_id"])
    assert feed_env[1].delete(f"{BASE}/posts/{post_id}", headers=auth(seed.PARENT)).status_code == 204
    # 지운 글은 누가 언제 지웠는지만 남고, 글 내용·사진 행·거기서 찾은 얼굴과 학습 자료는 없어진다.
    assert face_rows(feed_env, photo["id"]) == [] and not learned()
    if feed_env[0] == "mock":
        state = store.state()
        assert state.feed_posts[post_id]["body"] == "(지운 글)" and UUID(photo["id"]) not in state.feed_photos
    else:
        with transaction() as connection:
            assert connection.scalar(text("SELECT body FROM feed_posts WHERE id=:id"), {"id": post_id}) == "(지운 글)"
            assert connection.scalar(text("SELECT count(*) FROM feed_photos WHERE post_id=:id"), {"id": post_id}) == 0
    assert feed_env[1].get(photo["file_url"], headers=auth(seed.PARENT)).status_code == 404
