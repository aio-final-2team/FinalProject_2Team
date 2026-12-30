"""[TEST] M086: AI가 자동 확정한 얼굴도 다른 아이로 바꾸거나 '반 아이 아님'으로 고칠 수 있고, 이미 보낸 사진이면 앞서 본 집에서 내려간다."""

from agents.photos.faces import Face
from app.mock import seed
from tests.integration.api.helpers import BASE, err
from tests.integration.db.test_class_photos import (
    OTHER, PHOTO, VECTORS, assign, auth, created, listing, photo_env as photo_env, publish, rules,
)


def parent_album_ids(client, actor):
    res = client.get(f"{BASE}/class-photos", headers=auth(actor))
    assert res.status_code == 200, res.text
    return {p["id"] for p in res.json()["items"]}


def test_auto_confirmed_face_can_be_reassigned_or_marked_not_class_before_and_after_publish(photo_env, monkeypatch):
    client = photo_env[1]
    # 1) AI가 하늘(seed.CHILD)로 자동 확정한 사진(decided_by=None, decision="auto")
    photo = created(photo_env)
    face = photo["faces"][0]
    assert face["decision"] == "auto" and face["child_id"] == str(seed.CHILD) and face["decided_by"] is None

    # 2) 보내기 전: 다른 아이(OTHER=노을)로 정정 → 다시 '반 아이 아님'(None) → 다시 하늘로 복원
    assert assign(photo_env, photo, OTHER).status_code == 200
    day = listing(photo_env)
    assert day["children"] == [{"child_id": str(OTHER), "photo_ids": [photo["id"]]}]
    assert assign(photo_env, photo, None).status_code == 200
    assert listing(photo_env)["children"] == []
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    assert listing(photo_env)["children"] == [{"child_id": str(seed.CHILD), "photo_ids": [photo["id"]]}]

    # 3) 하늘 집에만 발송
    assert publish(photo_env, [photo["id"]]).status_code == 200
    assert photo["id"] in parent_album_ids(client, seed.PARENT)
    assert photo["id"] not in parent_album_ids(client, seed.PARENT_OTHER)
    assert client.get(photo["file_url"], headers=auth(seed.PARENT)).status_code == 200
    err(client.get(photo["file_url"], headers=auth(seed.PARENT_OTHER)), 404, "NOT_FOUND")

    # 4) 이미 보호자에게 나간 뒤 노을(OTHER)로 바꿈 → 앞서 본 하늘 집 앨범과 파일(404)에서 즉시 빠지고 노을 집에서 보임
    assert assign(photo_env, photo, OTHER).status_code == 200
    assert photo["id"] not in parent_album_ids(client, seed.PARENT)
    err(client.get(photo["file_url"], headers=auth(seed.PARENT)), 404, "NOT_FOUND")
    assert photo["id"] in parent_album_ids(client, seed.PARENT_OTHER)
    assert client.get(photo["file_url"], headers=auth(seed.PARENT_OTHER)).status_code == 200

    # 5) 이미 나간 뒤 '반 아이 아님'(None)으로 바꿈 → 어느 집에서도 안 보임(반 전체로 넓혀지지 않음)
    assert assign(photo_env, photo, None).status_code == 200
    assert photo["id"] not in parent_album_ids(client, seed.PARENT)
    assert photo["id"] not in parent_album_ids(client, seed.PARENT_OTHER)
    err(client.get(photo["file_url"], headers=auth(seed.PARENT_OTHER)), 404, "NOT_FOUND")

    # 6) 다른 날 사진에서도 자동 확정 얼굴 정정이 같은 규칙으로 동작한다
    monkeypatch.setattr(rules.faces, "detect", lambda data: [Face([20, 20, 130, 150], .99, VECTORS[0])])
    other_day = "2026-11-28"
    res = client.post(
        f"{BASE}/classrooms/{seed.CLASS_STAR}/class-photos",
        params={"taken_on": other_day},
        headers=auth(),
        files=[("files", ("[TEST]other-day.jpg", PHOTO, "image/jpeg"))],
    )
    assert res.status_code == 201, res.text
    day_other = client.get(f"{BASE}/classrooms/{seed.CLASS_STAR}/class-photos", params={"taken_on": other_day}, headers=auth()).json()
    other_photo = day_other["items"][0]
    assert assign(photo_env, other_photo, OTHER).status_code == 200
    assert publish(photo_env, [other_photo["id"]], day=other_day).status_code == 200
    assert other_photo["id"] in parent_album_ids(client, seed.PARENT_OTHER)
    assert other_photo["id"] not in parent_album_ids(client, seed.PARENT)
