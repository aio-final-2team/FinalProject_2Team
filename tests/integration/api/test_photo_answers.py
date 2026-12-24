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
