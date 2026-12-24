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
