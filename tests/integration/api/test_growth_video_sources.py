"""[TEST] M091: 성장 영상은 보호자가 볼 수 있는 이 아이의 소식 사진 3~12장만 쓰고, 어떤 사진으로 만들었는지 응답에 함께 알려 준다."""

from app.core import growth_videos
from app.mock import seed
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_feed import ORG, feed_backend as feed_backend, post, video_queue as video_queue


VIDEO_CREATE = f"{BASE}/children/{seed.CHILD}/growth-videos"
VIDEO_LATEST = f"{BASE}/children/{seed.CHILD}/growth-videos"


def test_growth_video_requires_three_visible_child_photos_and_returns_source_metadata(
    client, parent, parent_other, director, video_queue, feed_backend, monkeypatch,
):
    # 시드 기본 상태에서 하늘(seed.CHILD)은 반 사진 f02(1장) + 원 소식 f04(1장) = 2장뿐이라 422
    # 다른 반 아이와 함께 찍혀 보호자가 볼 수 없는 원 소식 사진, 다른 아이 사진은 장수에 넣지 않는다
    post(client, director, root=ORG, tags=[[seed.CHILD, seed.CHILD_OTHER]])
    post(client, director, root=ORG, tags=[[seed.demo_id("503")]])
    err(client.post(VIDEO_CREATE, headers=parent), 422, "VALIDATION_FAILED")

    # 3번째로 볼 수 있는 이 아이 사진(원 소식)을 올리면 생성되고 어떤 사진으로 만들었는지 오래된 순으로 알려 준다
    third = post(client, director, root=ORG, tags=[[seed.CHILD]])
    created = client.post(VIDEO_CREATE, headers=parent)
    assert created.status_code == 202, created.text
    body = created.json()
    assert "photo_ids" not in body and "storage_path" not in body
    expected = [
        (f"{BASE}/photos/{seed.demo_id('f02')}/file", "class"),
        (f"{BASE}/photos/{seed.demo_id('f04')}/file", "org"),
        (third["photos"][0]["file_url"], "org"),
    ]
    assert [(p["file_url"], p["lane"]) for p in body["photos"]] == expected
    assert all(p["created_at"] for p in body["photos"])

    # 최신 목록과 상세 조회에서도 같은 사진 출처 목록을 돌려준다
    latest = client.get(VIDEO_LATEST, headers=parent).json()["items"]
    assert len(latest) == 1 and [(p["file_url"], p["lane"]) for p in latest[0]["photos"]] == expected
    detail = client.get(f"{BASE}/growth-videos/{body['id']}", headers=parent).json()
    assert [(p["file_url"], p["lane"]) for p in detail["photos"]] == expected

    # 원본 원 소식 글이 숨겨져 영상이 만료되면 사진 출처 목록도 비워 숨긴 글 정보가 남지 않게 한다
    monkeypatch.setattr(growth_videos, "encode", lambda paths, output: (
        output.parent.mkdir(parents=True, exist_ok=True), output.write_bytes(b"[TEST] video")))
    growth_videos.run(body["id"])
    assert client.patch(f"{BASE}/posts/{third['id']}", headers=director, json={"status": "hidden"}).status_code == 200
    expired = client.get(f"{BASE}/growth-videos/{body['id']}", headers=parent).json()
    assert expired["status"] == "expired" and expired["photos"] == []
