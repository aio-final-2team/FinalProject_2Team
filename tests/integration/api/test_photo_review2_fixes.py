"""[TEST] 두 번째 사진 검토(REVIEW2) 1번·4번(가) 백엔드 회귀 시험(mock·DB 공통)."""

from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from sqlalchemy import text

from agents.photos.faces import Face
from app.core import class_photos as rules
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_photo_review_fixes import add_child, full_env as full_env, parent_photos
from tests.integration.db.test_class_photos import (
    OTHER, PHOTO, VECTORS, assign, auth, complete_photo_roster, created, publish,
)


def move_child_classroom(env, child_id, classroom_id):
    if env[0] == "mock":
        store.state().children[child_id].classroom_id = classroom_id
    else:
        with transaction() as conn:
            conn.execute(
                text("UPDATE children SET classroom_id=:room WHERE id=:id AND org_id=:org"),
                {"room": classroom_id, "id": child_id, "org": seed.ORG},
            )


def set_child_created_at(env, child_id, at):
    if env[0] == "mock":
        store.state().children[child_id].created_at = at
    else:
        with transaction() as conn:
            conn.execute(
                text("UPDATE children SET created_at=:at WHERE id=:id AND org_id=:org"),
                {"at": at, "id": child_id, "org": seed.ORG},
            )


def strip_publish_audiences(env, photo_id):
    """기록이 없는 옛 사진(sent_audiences 키가 없던 시절 발송된 사진)을 재현한다."""
    if env[0] == "mock":
        for ev in store.state().events:
            if ev.action == "class_photo_published":
                ev.detail.pop("sent_audiences", None)
    else:
        with transaction() as conn:
            conn.execute(
                text("""UPDATE events SET detail = detail - 'sent_audiences'
                        WHERE org_id=:org AND action='class_photo_published'"""),
                {"org": seed.ORG},
            )


def test_item1_transfer_and_new_child_removed_after_revert_with_unsettled_face(full_env, monkeypatch):
    """[TEST] 1번: 모르는 얼굴이 남은 발송 사진에서 전입·신입 아이를 잘못 골랐다가 되돌리면 그 집에서 바로 빠져야 한다."""
    client = full_env[1]
    complete_photo_roster(full_env)

    # 지난달부터 달빛반에 다니던 원아(created_at < published_at)
    transfer_child, transfer_parent = add_child(
        full_env, "전입민수", classroom_id=seed.CLASS_SUN, vector=VECTORS[20],
    )
    set_child_created_at(full_env, transfer_child, datetime.now(timezone.utc) - timedelta(days=30))

    # 월요일: 별빛반에서 '하늘 + 모르는 얼굴' 사진 발송 (처음 받은 집 = 하늘·노을)
    monkeypatch.setattr(
        rules.faces, "detect",
        lambda data: [Face([20, 20, 120, 140], .99, VECTORS[0]), Face([160, 20, 260, 140], .99, VECTORS[300])],
    )
    photo = created(full_env)
    known_face = next(f for f in photo["faces"] if f["child_id"] == str(seed.CHILD))
    unknown_face = next(f for f in photo["faces"] if f["child_id"] is None)
    assert client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(seed.CHILD)},
        headers=auth(),
    ).status_code == 200
    assert publish(full_env, [photo["id"]]).status_code == 200
    # 이미 보낸 사진을 한 번 더 publish 해도 처음 보낸 기록이 덮어씌워지지 않는다
    assert publish(full_env, [photo["id"]]).status_code == 200

    # 수요일: 민수가 달빛반 → 별빛반으로 반을 옮기고, 신입 아이도 새로 입학한다
    move_child_classroom(full_env, transfer_child, seed.CLASS_STAR)
    new_child, new_parent = add_child(full_env, "신입수아", classroom_id=seed.CLASS_STAR, vector=VECTORS[21])
    assert photo["id"] not in {p["id"] for p in parent_photos(client, transfer_parent)}
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent)}

    # 목요일 1) 실수로 전입 민수를 지정 → 민수 집에 보임, 신입 수아는 여전히 못 봄
    r1 = client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(transfer_child)},
        headers=auth(),
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["has_unsettled_faces"] is True
    assert photo["id"] in {p["id"] for p in parent_photos(client, transfer_parent)}
    assert client.get(photo["file_url"], headers=auth(transfer_parent)).status_code == 200
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent)}

    # 목요일 2) 곧바로 노을(OTHER)로 되돌림 → 민수 집에서 즉시 빠져야 하고(404), 처음 받은 하늘·노을 집은 유지
    r2 = client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(OTHER)},
        headers=auth(),
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["has_unsettled_faces"] is True
    assert photo["id"] not in {p["id"] for p in parent_photos(client, transfer_parent)}
    err(client.get(photo["file_url"], headers=auth(transfer_parent)), 404, "NOT_FOUND")
    assert photo["id"] in {p["id"] for p in parent_photos(client, seed.PARENT)}
    assert photo["id"] in {p["id"] for p in parent_photos(client, seed.PARENT_OTHER)}

    # 목요일 3) 민수 → 신입 수아 → '반 아이 아님'(None) 연쇄 변경·취소 시 민수·수아 모두 빠져야 한다(mock·DB 공통)
    assert client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(transfer_child)},
        headers=auth(),
    ).status_code == 200
    assert client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(new_child)},
        headers=auth(),
    ).status_code == 200
    assert photo["id"] not in {p["id"] for p in parent_photos(client, transfer_parent)}
    assert photo["id"] in {p["id"] for p in parent_photos(client, new_parent)}

    r3 = client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": None},
        headers=auth(),
    )
    assert r3.status_code == 200, r3.text
    assert photo["id"] not in {p["id"] for p in parent_photos(client, transfer_parent)}
    err(client.get(photo["file_url"], headers=auth(transfer_parent)), 404, "NOT_FOUND")
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent)}
    err(client.get(photo["file_url"], headers=auth(new_parent)), 404, "NOT_FOUND")
    # 모르는 얼굴이 남아 있어 처음 받은 하늘·노을 집은 그대로 유지
    assert photo["id"] in {p["id"] for p in parent_photos(client, seed.PARENT)}
    assert photo["id"] in {p["id"] for p in parent_photos(client, seed.PARENT_OTHER)}

    # 목요일 4) 마지막 모르는 얼굴까지 '반 아이 아님'으로 확정 → 모든 집에서 내려감
    r4 = client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{unknown_face['id']}",
        json={"child_id": None},
        headers=auth(),
    )
    assert r4.status_code == 200, r4.text
    assert r4.json()["has_unsettled_faces"] is False
    assert r4.json()["sent_audience_count"] == 0
    assert photo["id"] not in {p["id"] for p in parent_photos(client, seed.PARENT)}
    assert photo["id"] not in {p["id"] for p in parent_photos(client, seed.PARENT_OTHER)}
    err(client.get(photo["file_url"], headers=auth(seed.PARENT)), 404, "NOT_FOUND")


def test_item1_legacy_photo_without_publish_record_errs_narrower(full_env, monkeypatch):
    """[TEST] 1번: 처음 보낸 기록이 없는 옛 사진도 이름을 떼면 더 넓게 보이지 않는 쪽으로 빠지고 새 원아로 넓혀지지 않는다."""
    client = full_env[1]
    complete_photo_roster(full_env)

    transfer_child, transfer_parent = add_child(
        full_env, "옛전입", classroom_id=seed.CLASS_SUN, vector=VECTORS[22],
    )
    set_child_created_at(full_env, transfer_child, datetime.now(timezone.utc) - timedelta(days=30))

    monkeypatch.setattr(
        rules.faces, "detect",
        lambda data: [Face([20, 20, 120, 140], .99, VECTORS[0]), Face([160, 20, 260, 140], .99, VECTORS[300])],
    )
    photo = created(full_env)
    known_face = next(f for f in photo["faces"] if f["child_id"] == str(seed.CHILD))
    assert client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(seed.CHILD)},
        headers=auth(),
    ).status_code == 200
    assert publish(full_env, [photo["id"]]).status_code == 200
    # 기록이 없던 옛 사진 상태로 만든다
    strip_publish_audiences(full_env, photo["id"])

    move_child_classroom(full_env, transfer_child, seed.CLASS_STAR)
    new_child, new_parent = add_child(full_env, "옛신입", classroom_id=seed.CLASS_STAR, vector=VECTORS[23])

    # 실수로 전입 아이 지정 후 되돌리기 → 전입 아이는 빠져야 하고, 신입 아이도 보이면 안 된다
    assert client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": str(transfer_child)},
        headers=auth(),
    ).status_code == 200
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent)}

    assert client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{known_face['id']}",
        json={"child_id": None},
        headers=auth(),
    ).status_code == 200
    assert photo["id"] not in {p["id"] for p in parent_photos(client, transfer_parent)}
    err(client.get(photo["file_url"], headers=auth(transfer_parent)), 404, "NOT_FOUND")
    assert photo["id"] not in {p["id"] for p in parent_photos(client, new_parent)}

    # 다른 날 사진의 sent_audience가 비어 있는 옛 기록도 현재 반 전체로 넓혀지지 않는다
    other_day = "2026-11-20"
    res = client.post(
        f"{BASE}/classrooms/{seed.CLASS_STAR}/class-photos",
        params={"taken_on": other_day},
        headers=auth(),
        files=[("files", ("[TEST]legacy.jpg", PHOTO, "image/jpeg"))],
    )
    assert res.status_code == 201, res.text
    day_other = client.get(
        f"{BASE}/classrooms/{seed.CLASS_STAR}/class-photos",
        params={"taken_on": other_day},
        headers=auth(),
    ).json()
    legacy_photo = day_other["items"][0]
    legacy_known = next(f for f in legacy_photo["faces"] if f["child_id"] == str(seed.CHILD))
    assert client.patch(
        f"{BASE}/class-photos/{legacy_photo['id']}/faces/{legacy_known['id']}",
        json={"child_id": str(seed.CHILD)},
        headers=auth(),
    ).status_code == 200
    assert publish(full_env, [legacy_photo["id"]], day=other_day).status_code == 200
    strip_publish_audiences(full_env, legacy_photo["id"])
    # 강제로 sent_audience를 비운 옛 사진에서도 unknown이 남아 있다고 반 전체로 넓혀지지 않는다
    if full_env[0] == "mock":
        store.state().class_photos[legacy_photo["id"] if not isinstance(legacy_photo["id"], str) else __import__("uuid").UUID(legacy_photo["id"])]["sent_audience"] = None
    else:
        with transaction() as conn:
            conn.execute(
                text("UPDATE class_photos SET sent_audience=NULL WHERE id=:id"),
                {"id": legacy_photo["id"]},
            )
    assert client.patch(
        f"{BASE}/class-photos/{legacy_photo['id']}/faces/{legacy_known['id']}",
        json={"child_id": str(OTHER)},
        headers=auth(),
    ).status_code == 200
    assert legacy_photo["id"] in {p["id"] for p in parent_photos(client, seed.PARENT_OTHER)}
    assert legacy_photo["id"] not in {p["id"] for p in parent_photos(client, transfer_parent)}
    assert legacy_photo["id"] not in {p["id"] for p in parent_photos(client, new_parent)}


def test_item4a_remaining_org_posts_report_can_delete_by_author(full_env):
    """[TEST] 4(가): 원 소식에 같은 사진이 남아 있을 때 내가 지울 수 있는 글(can_delete=True)과 타인 글(can_delete=False)을 구분한다."""
    client = full_env[1]
    complete_photo_roster(full_env)
    photo = created(full_env)
    assert publish(full_env, [photo["id"]]).status_code == 200

    raw = client.get(photo["file_url"], headers=auth(seed.TEACHER)).content
    # 원장님이 같은 사진을 원 소식에 올림
    dir_res = client.post(
        f"{BASE}/organizations/{seed.ORG}/posts",
        headers=auth(seed.DIRECTOR),
        files=[("files", ("[TEST]dir.jpg", raw, "image/jpeg"))],
        data={"body": "[TEST] 원장님 원 소식", "child_ids": json.dumps([[str(seed.CHILD)]])},
    )
    assert dir_res.status_code == 201, dir_res.text
    dir_post_id = dir_res.json()["post"]["id"]

    # 담임도 같은 사진을 원 소식에 올림
    tea_res = client.post(
        f"{BASE}/organizations/{seed.ORG}/posts",
        headers=auth(seed.TEACHER),
        files=[("files", ("[TEST]tea.jpg", raw, "image/jpeg"))],
        data={"body": "[TEST] 담임 원 소식", "child_ids": json.dumps([[str(seed.CHILD)]])},
    )
    assert tea_res.status_code == 201, tea_res.text
    tea_post_id = tea_res.json()["post"]["id"]

    # 담임이 얼굴을 바꿀 때: 담임 글은 can_delete=True, 원장님 글은 can_delete=False
    tea_patch = assign(full_env, photo, OTHER)
    assert tea_patch.status_code == 200, tea_patch.text
    by_id = {p["post_id"]: p for p in tea_patch.json()["remaining_copies"]["org_posts"]}
    assert set(by_id) == {dir_post_id, tea_post_id}
    assert by_id[tea_post_id]["can_delete"] is True
    assert by_id[dir_post_id]["can_delete"] is False

    # 실제로 담임은 원장님 글을 삭제할 수 없다(403)
    err(client.delete(f"{BASE}/posts/{dir_post_id}", headers=auth(seed.TEACHER)), 403, "FORBIDDEN")

    # 원장님이 얼굴을 바꿀 때: 원장님 글은 can_delete=True, 담임 글은 can_delete=False
    dir_patch = client.patch(
        f"{BASE}/class-photos/{photo['id']}/faces/{photo['faces'][0]['id']}",
        json={"child_id": str(seed.CHILD)},
        headers=auth(seed.DIRECTOR),
    )
    assert dir_patch.status_code == 200, dir_patch.text
    dir_by_id = {p["post_id"]: p for p in dir_patch.json()["remaining_copies"]["org_posts"]}
    assert dir_by_id[dir_post_id]["can_delete"] is True
    assert dir_by_id[tea_post_id]["can_delete"] is False
