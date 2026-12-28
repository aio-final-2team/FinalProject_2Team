"""[TEST] 얼굴을 못 찾은 사진에 선생님이 한 답('아이 없음'·'이 아이가 있어요')이 서버에 남고 그 집에 갈 수 있는지 봐요."""

from app.mock import seed
from tests.integration.api.helpers import BASE, err
from tests.integration.db.test_class_photos import auth, created, listing, photo_env as photo_env, publish
from tests.integration.db.test_class_photos import rules


def answer_empty(client, key, confirmed=True):
    return client.put(f"{BASE}/class-photos/{key}/no-children", headers=auth(), json={"confirmed": confirmed})


def tag(client, key, children, actor=seed.TEACHER):
    return client.put(f"{BASE}/class-photos/{key}/children", headers=auth(actor),
                      json={"child_ids": [str(c) for c in children]})


def test_no_children_answer_is_returned_until_undone(photo_env, monkeypatch):
    client = photo_env[1]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    key = created(photo_env)["id"]
    assert listing(photo_env)["no_children"] == []
    assert answer_empty(client, key).status_code == 204
    assert listing(photo_env)["no_children"] == [key]
    assert answer_empty(client, key, False).status_code == 204
    assert listing(photo_env)["no_children"] == []


def test_teacher_tags_child_on_faceless_photo_and_sends_it_home(photo_env, monkeypatch):
    client = photo_env[1]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    key = created(photo_env)["id"]
    assert answer_empty(client, key).status_code == 204
    assert tag(client, key, [seed.CHILD]).status_code == 204
    day = listing(photo_env)
    assert day["children"] == [{"child_id": str(seed.CHILD), "photo_ids": [key]}]
    assert day["no_children"] == [] and day["review"] == [] and key not in day["unclassified"]
    assert publish(photo_env, [key]).status_code == 200
    parent = client.get(f"{BASE}/class-photos", headers=auth(seed.PARENT)).json()["items"]
    assert [p["id"] for p in parent] == [key]
    other = client.get(f"{BASE}/class-photos", headers=auth(seed.PARENT_OTHER)).json()["items"]
    assert key not in [p["id"] for p in other]


def test_teacher_tag_can_be_undone_and_is_checked(photo_env, monkeypatch):
    client = photo_env[1]
    detected = created(photo_env)["id"]  # 사진 AI가 하늘을 붙인 사진에는 손으로 더하지 않아요.
    err(tag(client, detected, [seed.CHILD_OTHER]), 409, "INVALID_TRANSITION")
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    key = created(photo_env)["id"]
    err(tag(client, key, [seed.demo_id("5501")]), 422, "VALIDATION_FAILED")  # 다른 반 아이
    err(tag(client, key, [seed.CHILD], actor=seed.TEACHER_OTHER), 404, "NOT_FOUND")
    err(tag(client, key, [seed.CHILD], actor=seed.PARENT), 403, "FORBIDDEN_ROLE")
    assert tag(client, key, [seed.CHILD]).status_code == 204
    assert tag(client, key, []).status_code == 204
    day = listing(photo_env)
    assert day["children"] == [{"child_id": str(seed.CHILD), "photo_ids": [detected]}]
    assert key in day["unclassified"]
    assert answer_empty(client, key).status_code == 204  # 되돌리면 다시 '아이 없음'으로 답할 수 있어요.


def test_group_photo_with_an_unknown_face_goes_to_every_home_in_the_class(photo_env, monkeypatch):
    """[TEST] 얼굴을 모두 알아본 사진은 나온 아이 집에만, 못 알아본 얼굴이 하나라도 있으면 그 반 모든 집에 가요(지혜 12/24)."""
    from agents.photos.faces import Face
    from tests.integration.db.test_class_photos import VECTORS, assign

    client = photo_env[1]
    found = created(photo_env)
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[0]),
                                                             Face([200, 20, 310, 150], .99, VECTORS[300])])
    group = created(photo_env)
    assert len(group["faces"]) == 2
    for photo in (found, group):  # 담임이 하늘을 확인해요. 다른 얼굴은 아무도 정하지 않은 채로 둬요
        face = next(f for f in photo["faces"] if f["child_id"] == str(seed.CHILD))
        assert assign(photo_env, {**photo, "faces": [face]}, seed.CHILD).status_code == 200
    assert publish(photo_env, [found["id"], group["id"]]).status_code == 200
    seen = lambda actor: {p["id"] for p in client.get(f"{BASE}/class-photos", headers=auth(actor)).json()["items"]}
    assert seen(seed.PARENT) == {found["id"], group["id"]}
    assert seen(seed.PARENT_OTHER) == {group["id"]}  # 노을 집(같은 반)·바다(다른 반)는 같은 보호자
    err(client.get(found["file_url"], headers=auth(seed.PARENT_OTHER)), 404, "NOT_FOUND")


def group_photo(photo_env, monkeypatch):
    """[TEST] 하늘과, 아무도 정하지 않은 모르는 얼굴이 같이 나온 사진이에요. 담임이 하늘을 확인해요."""
    from agents.photos.faces import Face
    from tests.integration.db.test_class_photos import VECTORS, assign

    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[0]),
                                                             Face([200, 20, 310, 150], .99, VECTORS[300])])
    photo = created(photo_env)
    face = next(f for f in photo["faces"] if f["child_id"] == str(seed.CHILD))
    assert assign(photo_env, {**photo, "faces": [face]}, seed.CHILD).status_code == 200
    return photo, next(f for f in photo["faces"] if f["id"] != face["id"])


def join_class(photo_env, guardian):
    """[TEST] 사진을 보낸 뒤에 같은 반에 들어온 아이예요. 보호자는 다른 반 아이의 보호자예요."""
    from uuid import uuid4
    from sqlalchemy import text
    from app.mock import store

    child = uuid4()
    if photo_env[0] == "mock":
        store.state().children[child] = store.Child(child, seed.ORG, seed.CLASS_STAR, "[TEST] 전입 아이", [guardian])
        return
    from app.core.db import transaction
    with transaction() as connection:
        connection.execute(text("INSERT INTO children(id,org_id,classroom_id,display_name) VALUES (:id,:org,:room,'[TEST] 전입 아이')"),
                           {"id": child, "org": seed.ORG, "room": seed.CLASS_STAR})
        connection.execute(text("INSERT INTO child_guardians(child_id,org_id,user_id,relation) VALUES (:c,:o,:u,'mother')"),
                           {"c": child, "o": seed.ORG, "u": guardian})


def album(client, actor):
    return {p["id"] for p in client.get(f"{BASE}/class-photos", headers=auth(actor)).json()["items"]}


def test_sent_photo_keeps_the_homes_decided_when_it_was_sent(photo_env, monkeypatch):
    """[TEST] 받는 집은 보낼 때 정해요. 나중에 들어온 아이 집에는 들어오기 전에 보낸 사진이 보이지 않아요(영민 #767)."""
    from tests.integration.db.test_class_photos import assign

    client, newcomer = photo_env[1], seed.demo_id("4501")  # 햇살반 도윤 보호자
    wide, _ = group_photo(photo_env, monkeypatch)
    narrow, stranger = group_photo(photo_env, monkeypatch)
    assert assign(photo_env, {**narrow, "faces": [stranger]}, None).status_code == 200  # '반 아이 아님'
    assert publish(photo_env, [wide["id"], narrow["id"]]).status_code == 200
    assert album(client, seed.PARENT) == {wide["id"], narrow["id"]}
    assert album(client, seed.PARENT_OTHER) == {wide["id"]}  # 하늘 + 모르는 얼굴은 반 모든 집, + '반 아이 아님'은 하늘 집만
    join_class(photo_env, newcomer)
    assert album(client, newcomer) == set()
    err(client.get(wide["file_url"], headers=auth(newcomer)), 404, "NOT_FOUND")


def test_teacher_fix_after_sending_decides_that_photo_again(photo_env, monkeypatch):
    """[TEST] 보낸 뒤 선생님이 모르는 얼굴을 고치면 그 사진만 받는 집을 다시 정해요."""
    from tests.integration.db.test_class_photos import assign

    client = photo_env[1]
    fixed, stranger = group_photo(photo_env, monkeypatch)
    kept, _ = group_photo(photo_env, monkeypatch)
    assert publish(photo_env, [fixed["id"], kept["id"]]).status_code == 200
    assert album(client, seed.PARENT_OTHER) == {fixed["id"], kept["id"]}
    assert assign(photo_env, {**fixed, "faces": [stranger]}, None).status_code == 200
    assert album(client, seed.PARENT_OTHER) == {kept["id"]}
    assert album(client, seed.PARENT) == {fixed["id"], kept["id"]}


def test_saved_homes_still_drop_a_family_that_revoked_face_consent(photo_env, monkeypatch):
    """[TEST] 보낼 때 정한 집이라도, 지금 동의를 거둔 아이의 집은 바로 빠져요."""
    from app.core.constants import CONSENT_VERSION
    from app.mock import store

    client = photo_env[1]
    photo, _ = group_photo(photo_env, monkeypatch)
    assert publish(photo_env, [photo["id"]]).status_code == 200
    assert album(client, seed.PARENT) == {photo["id"]}
    if photo_env[0] == "mock":
        store.state().consents.pop((seed.ORG, seed.PARENT, "child_face", CONSENT_VERSION))
    else:
        from tests.integration.db.test_class_photos import revoke
        revoke("child_face")
    assert album(client, seed.PARENT) == set()
    assert album(client, seed.PARENT_OTHER) == {photo["id"]}


def test_undoing_a_picked_child_does_not_bring_back_the_old_no_children_answer(photo_env, monkeypatch):
    """[TEST] '아이 없음' → 아이 지정 → 되돌리기면 다시 '확인 안 됨'이에요. 예전 답으로 사진을 AI에 보내지 않아요."""
    from uuid import UUID
    from app import backend

    client = photo_env[1]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    key = created(photo_env)["id"]

    def can_send():
        if photo_env[0] == "mock":
            return backend.class_photos.photo_send_check(seed.ORG, seed.CLASS_STAR)(UUID(key), [])
        from app.core.db import transaction
        with transaction() as connection:
            return backend.class_photos.photo_send_check(connection, seed.ORG, seed.CLASS_STAR, [key])(UUID(key), [])

    assert answer_empty(client, key).status_code == 204 and can_send()
    assert tag(client, key, [seed.CHILD]).status_code == 204
    assert tag(client, key, []).status_code == 204
    assert listing(photo_env)["no_children"] == [] and not can_send()
    assert answer_empty(client, key).status_code == 204 and can_send()  # 다시 답하면 그 답을 써요


def test_picked_child_on_a_photo_with_an_unknown_face_goes_only_to_that_home(photo_env, monkeypatch):
    """[TEST] 모르는 얼굴만 있는 사진에서 '있어요'로 고르면 그 집에만 가요. 되돌리면 그 얼굴은 다시 아무도 정하지 않은 얼굴이에요."""
    from agents.photos.faces import Face
    from tests.integration.db.test_class_photos import VECTORS

    client = photo_env[1]
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([200, 20, 310, 150], .99, VECTORS[300])])
    key = created(photo_env)["id"]
    unknown = lambda: next(f for p in listing(photo_env)["items"] if p["id"] == key for f in p["faces"] if f["det"])
    assert tag(client, key, [seed.CHILD]).status_code == 204
    assert unknown()["decided_by"] == str(seed.TEACHER)
    assert tag(client, key, []).status_code == 204
    assert unknown()["decided_by"] is None and unknown()["decided_at"] is None
    assert tag(client, key, [seed.CHILD]).status_code == 204
    assert publish(photo_env, [key]).status_code == 200
    assert album(client, seed.PARENT) == {key}
    assert album(client, seed.PARENT_OTHER) == set()
