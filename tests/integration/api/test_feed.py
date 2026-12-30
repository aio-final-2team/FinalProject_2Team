"""[제안] T54·AC-06: 같은 HTTP 계약을 mock·임시 PostgreSQL에서 검사해요."""

import json
import re
from io import BytesIO
from PIL import Image
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core import config, media
from app.core.constants import CONSENT_VERSION, MAX_PHOTO_BYTES, MAX_POST_BYTES
from app.core.auth import issue_token
from app.core.db import transaction
from app.mock import feed, seed, store
from tests.integration.api.notification_clock import notification_daytime as notification_daytime
from tests.integration.api.helpers import BASE, err

CLASS = f"{BASE}/classrooms/{seed.CLASS_STAR}"
ORG = f"{BASE}/organizations/{seed.ORG}"


@pytest.fixture(autouse=True, params=["mock", "db"])
def feed_backend(request, monkeypatch, tmp_path, _reset_store):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.feed import feed as db_feed
        modules = users, db_feed
        from app.modules.feed import growth_videos
        from app.modules.notifications import notifications
    else:
        store.reset()
        modules = store, feed
        from app.mock import growth_videos
        from app.mock import notifications
    for name, module in zip(("users", "feed"), modules, strict=True):
        monkeypatch.setattr(backend, name, module)
    monkeypatch.setattr(backend, "growth_videos", growth_videos)
    monkeypatch.setattr(backend, "notifications", notifications)
    return request.param


def create(client, actor, root=CLASS, tags=None, data=None, body="[TEST] 가상 피드", **fields):
    tags = [[]] if tags is None else tags
    files = [("files", ("virtual.exe", data or seed.feed_png(), "application/octet-stream")) for _ in tags]
    return client.post(root + "/posts", headers=actor, files=files,
                       data={"body": body, "child_ids": json.dumps([[str(c) for c in t] for t in tags]), **fields})


def post(client, actor, **kwargs):
    response = create(client, actor, **kwargs)
    assert response.status_code == 201, response.text
    return response.json()["post"]


def test_upload_stores_metadata_free_jpeg_and_reports_clean_size(client, parent):
    exif = Image.Exif()
    exif.update({271: "[TEST] Make", 274: 6, 34853: {1: "N", 2: (37., 30., 0.)}})
    output = BytesIO()
    Image.new("RGB", (16, 12), "blue").save(output, "JPEG", exif=exif)
    original = output.getvalue()
    photo = post(client, parent, data=original)["photos"][0]
    saved = backend.feed.file(backend.users.get_user(seed.PARENT), UUID(photo["id"]))
    data = media.path(saved["storage_path"]).read_bytes()
    assert dict(Image.open(BytesIO(data)).getexif()) == {274: 6}
    assert data == media.strip_metadata(original) and len(data) < len(original)
    assert photo["size_bytes"] == saved["size_bytes"] == len(data)
    assert saved["sha256"] == media.inspect(data)["sha256"]
    assert client.get(photo["file_url"], headers=parent).content == data
    oversized = original + b"x" * (MAX_PHOTO_BYTES + 1 - len(original))
    assert len(media.strip_metadata(oversized)) <= MAX_PHOTO_BYTES
    err(create(client, parent, data=oversized), 422, "VALIDATION_FAILED")


def audit(mode):
    if mode == "mock":
        return [e.__dict__ for e in store.state().events]
    with transaction() as connection:
        return [dict(e) for e in connection.execute(text("SELECT * FROM events ORDER BY id")).mappings()]


def unlink(mode, child_id, user_id):
    if mode == "mock":
        child = store.state().children[child_id]
        child.guardian_ids = [u for u in child.guardian_ids if u != user_id]
    else:
        with transaction() as connection:
            connection.execute(text("DELETE FROM child_guardians WHERE child_id=:child AND user_id=:user"),
                               {"child": child_id, "user": user_id})


@pytest.mark.parametrize("actor", ["teacher", "director", "parent_other"])
def test_class_all_read_surfaces_and_write_deny_with_persistent_events(client, parent, actor, request, feed_backend):
    own = post(client, parent)
    if actor == "parent_other":
        unlink(feed_backend, seed.demo_id("503"), seed.PARENT_OTHER)
    headers = {**request.getfixturevalue(actor), "X-Request-ID": "t54-denied"}
    before = len(audit(feed_backend))
    for path in (CLASS + "/posts", CLASS + "/albums", f"{BASE}/posts/{own['id']}", own["photos"][0]["file_url"]):
        err(client.get(path, headers=headers), 403, "FORBIDDEN")
    err(create(client, headers), 403, "FORBIDDEN")
    denied = audit(feed_backend)[before:]
    assert len(denied) == 5 and all(e["action"] == "permission_denied" for e in denied)
    assert all(e["detail"]["trace_id"] == "t54-denied" for e in denied)


def test_org_every_member_can_read_and_write_and_file_has_private_headers(client, parent, parent_other, teacher, teacher_other, director):
    for actor in (parent, parent_other, teacher, teacher_other, director):
        own = post(client, actor, root=ORG)
        assert client.get(ORG + "/posts", headers=actor).status_code == 200
        assert client.get(ORG + "/albums", headers=actor).status_code == 200
        response = client.get(own["photos"][0]["file_url"], headers=parent)
        assert response.status_code == 200 and response.content == seed.feed_png()
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["content-type"] == "image/png"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-disposition"] == "inline"
        assert "storage_path" not in json.dumps(own) and "sha256" not in json.dumps(own)


def test_foreign_organization_is_404_even_for_real_post_photo_child_and_class(client, parent, feed_backend):
    own = post(client, parent)
    foreign = uuid4()
    user_id = uuid4()
    if feed_backend == "mock":
        store.state().users[user_id] = store.User(user_id, foreign, "parent", "foreign", "unused", "[TEST] 외부")
    else:
        with transaction() as connection:
            connection.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] 외부')"), {"id": foreign})
            connection.execute(text("""
                INSERT INTO users(id,org_id,role,login_id,display_name,password_hash)
                VALUES (:id,:org,'parent',:login,'[TEST] 외부','unused')
            """), {"id": user_id, "org": foreign, "login": str(user_id)})
    headers = {"Authorization": "Bearer " + issue_token(backend.users.get_user(user_id))}
    for path in (CLASS + "/posts", CLASS + "/albums", ORG + "/posts", ORG + "/albums",
                 f"{BASE}/posts/{own['id']}", own["photos"][0]["file_url"]):
        err(client.get(path, headers=headers), 404, "NOT_FOUND")
    err(create(client, headers), 404, "NOT_FOUND")
    err(create(client, headers, root=ORG), 404, "NOT_FOUND")
    err(create(client, headers, data=b"invalid"), 404, "NOT_FOUND")


def photo_access(client, actor, lane, own, expected):
    detail = client.get(f"{BASE}/posts/{own['id']}", headers=actor).json()["post"]
    listed = next(p for p in client.get(lane + "/posts", headers=actor).json()["items"] if p["id"] == own["id"])
    album = client.get(lane + "/albums", headers=actor).json()
    assert [p["id"] for p in detail["photos"]] == [p["id"] for p in listed["photos"]] == [
        p["id"] for p in own["photos"] if p["id"] in expected]
    assert {p["id"] for p in album["items"]}.intersection(p["id"] for p in own["photos"]) == expected
    assert album["total"] == len(album["items"])
    for photo in own["photos"]:
        response = client.get(photo["file_url"], headers=actor)
        assert response.status_code == (200 if photo["id"] in expected else 404)
        if response.status_code == 200:
            assert response.content == seed.feed_png()
    assert all("child_ids" not in p for p in detail["photos"])


def test_class_photos_visible_to_all_same_class_guardians(client, parent, parent_other, teacher):
    own = post(client, parent, tags=[[seed.CHILD], []])
    for actor in (parent, parent_other):
        photo_access(client, actor, CLASS, own, {p["id"] for p in own["photos"]})
    err(client.get(own["photos"][0]["file_url"], headers=teacher), 403, "FORBIDDEN")
    album = client.get(CLASS + "/albums", headers=parent, params={"child_id": str(seed.CHILD)}).json()
    assert own["photos"][0]["id"] in {p["id"] for p in album["items"]}
    assert own["photos"][1]["id"] not in {p["id"] for p in album["items"]}
    err(client.get(CLASS + "/albums", headers=parent, params={"child_id": str(seed.CHILD_OTHER)}), 403, "FORBIDDEN")
    path = f"{BASE}/children/{seed.CHILD}/photo-scope"
    assert client.get(path, headers=parent).status_code == 404
    assert client.patch(path, headers=parent, json={"removed": True}).status_code == 404


def test_org_child_photos_require_same_class_except_author(client, parent, parent_other, teacher, teacher_other,
                                                            director, feed_backend):
    own = post(client, parent_other, root=ORG, tags=[[seed.CHILD], []])
    for actor in (parent, parent_other, teacher, teacher_other, director):
        photo_access(client, actor, ORG, own, {p["id"] for p in own["photos"]})
    unlink(feed_backend, seed.demo_id("503"), seed.PARENT_OTHER)
    photo_access(client, parent_other, ORG, own, {p["id"] for p in own["photos"]})
    photo_access(client, parent, ORG, own, {p["id"] for p in own["photos"]})
    other = post(client, parent, root=ORG, tags=[[seed.CHILD], []])
    photo_access(client, parent_other, ORG, other, {other["photos"][1]["id"]})


def test_org_mixed_class_photo_requires_guardian_in_both_classes(client, parent, parent_other, teacher, feed_backend):
    own = post(client, parent_other, root=ORG, tags=[[seed.CHILD, seed.CHILD_OTHER]])
    photo_access(client, parent_other, ORG, own, {own["photos"][0]["id"]})
    photo_access(client, parent, ORG, own, set())
    photo_access(client, teacher, ORG, own, {own["photos"][0]["id"]})
    unlink(feed_backend, seed.demo_id("503"), seed.PARENT_OTHER)
    photo_access(client, parent_other, ORG, own, {own["photos"][0]["id"]})


def test_untagged_org_photo_visible_to_every_lane_member(client, parent, parent_other, teacher, teacher_other,
                                                       director, feed_backend):
    own = post(client, teacher, root=ORG)
    unlink(feed_backend, seed.demo_id("503"), seed.PARENT_OTHER)
    for actor in (parent, parent_other, teacher, teacher_other, director):
        photo_access(client, actor, ORG, own, {own["photos"][0]["id"]})


def test_author_delete_erases_files_and_hidden_post_can_still_be_deleted(client, parent, parent_other, director, feed_backend):
    own = post(client, parent, root=ORG, tags=[[], []])
    paths = [media.path(backend.feed.file(backend.users.get_user(seed.PARENT), UUID(p["id"]))["storage_path"]) for p in own["photos"]]
    err(client.delete(f"{BASE}/posts/{own['id']}", headers=parent_other), 403, "FORBIDDEN")
    err(client.delete(f"{BASE}/posts/{own['id']}", headers=director), 403, "FORBIDDEN")
    assert all(p.is_file() for p in paths)
    assert client.patch(f"{BASE}/posts/{own['id']}", headers=director, json={"status": "hidden"}).status_code == 200
    assert client.delete(f"{BASE}/posts/{own['id']}", headers=parent).status_code == 204
    assert all(not p.exists() for p in paths)
    err(client.get(f"{BASE}/posts/{own['id']}", headers=parent), 404, "NOT_FOUND")
    for photo in own["photos"]:
        err(client.get(photo["file_url"], headers=parent), 404, "NOT_FOUND")
    assert any(e["action"] == "feed_post_deleted" for e in audit(feed_backend))


def test_director_hide_only_org_and_hidden_photos_disappear_everywhere(client, parent, teacher, director, feed_backend):
    own = post(client, parent, root=ORG)
    err(client.patch(f"{BASE}/posts/{own['id']}", headers=teacher, json={"status": "hidden"}), 403, "FORBIDDEN")
    for _ in range(2):
        assert client.patch(f"{BASE}/posts/{own['id']}", headers=director, json={"status": "hidden"}).status_code == 200
    for actor in (parent, director):
        err(client.get(f"{BASE}/posts/{own['id']}", headers=actor), 404, "NOT_FOUND")
        err(client.get(own["photos"][0]["file_url"], headers=actor), 404, "NOT_FOUND")
        assert own["id"] not in {p["id"] for p in client.get(ORG + "/posts", headers=actor).json()["items"]}
        assert own["photos"][0]["id"] not in {p["id"] for p in client.get(ORG + "/albums", headers=actor).json()["items"]}
    assert len([e for e in audit(feed_backend) if e["action"] == "feed_post_hidden"]) == 1
    other = post(client, parent)
    err(client.patch(f"{BASE}/posts/{other['id']}", headers=director, json={"status": "hidden"}), 403, "FORBIDDEN")


@pytest.mark.parametrize("case", ["body-empty", "body-long", "too-many", "too-big", "bad-magic", "tag-other-class", "tag-unknown", "tag-duplicate", "tag-count", "tag-json"])
def test_upload_rejects_invalid_input_without_files_or_partial_post(client, parent, case, tmp_path, feed_backend):
    before = set(tmp_path.iterdir())
    fields = {}
    if case == "body-empty":
        fields["body"] = " "
    if case == "body-long":
        fields["body"] = "x" * 2001
    if case == "too-many":
        fields["tags"] = [[]] * 11
    if case == "too-big":
        fields["data"] = seed.feed_png() + b"x" * MAX_PHOTO_BYTES
    if case == "bad-magic":
        fields["data"] = b"pretend.png"
    if case == "tag-other-class":
        fields["tags"] = [[seed.CHILD_OTHER]]
    if case == "tag-unknown":
        fields["tags"] = [[uuid4()]]
    if case == "tag-duplicate":
        fields["tags"] = [[seed.CHILD, seed.CHILD]]
    if case == "tag-count":
        fields["child_ids"] = "[[],[]]"
    if case == "tag-json":
        fields["child_ids"] = "oops"
    total = client.get(CLASS + "/posts", headers=parent).json()["total"]
    err(create(client, parent, **fields), 422, "VALIDATION_FAILED")
    assert set(tmp_path.iterdir()) == before
    assert client.get(CLASS + "/posts", headers=parent).json()["total"] == total


def test_text_only_and_ten_photos_and_existing_list_pagination(client, parent):
    text_post = post(client, parent, tags=[])
    assert text_post["photos"] == []
    own = post(client, parent, tags=[[]] * 10)
    assert len(own["photos"]) == 10
    for suffix in ("/posts", "/albums"):
        result = client.get(CLASS + suffix, headers=parent, params={"size": 1, "sort": "created_at"}).json()
        assert result["size"] == 1 and len(result["items"]) == 1 and result["page"] == 1
        assert client.get(CLASS + suffix, headers=parent, params={"page": 10**30}).json()["items"] == []
        err(client.get(CLASS + suffix, headers=parent, params={"size": 101}), 422, "VALIDATION_FAILED")
        err(client.get(CLASS + suffix, headers=parent, params={"sort": "bad"}), 422, "VALIDATION_FAILED")
    rows = client.get(CLASS + "/posts", headers=parent).json()["items"]
    assert [p["id"] for p in rows[:2]] == [own["id"], text_post["id"]]


def test_seed_posts_five_photos_and_anonymous_rejection(client, parent, feed_backend):
    for root in (CLASS, ORG):
        assert client.get(root + "/posts", headers=parent).json()["total"] == (2 if root == CLASS else 3)
        err(client.get(root + "/posts"), 401, "UNAUTHENTICATED")
    rows = [p for root in (CLASS, ORG) for p in client.get(root + "/posts", headers=parent).json()["items"]]
    assert {p["id"] for p in rows} == {str(p["id"]) for p in seed.FEED_POSTS}
    assert len(seed.FEED_PHOTOS) == 5
    err(client.get(f"{BASE}/photos/{seed.FEED_PHOTOS[0][0]}/file"), 401, "UNAUTHENTICATED")


@pytest.mark.parametrize("photo_id,post_id,tags", seed.FEED_PHOTOS)
def test_seed_photo_file_is_fixture_jpeg(client, parent, parent_other, teacher, photo_id, post_id, tags):
    author = next(p["author_id"] for p in seed.FEED_POSTS if p["id"] == post_id)
    headers = {seed.PARENT: parent, seed.PARENT_OTHER: parent_other, seed.TEACHER: teacher}[author]
    response = client.get(f"{BASE}/photos/{photo_id}/file", headers=headers)
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    assert response.content.startswith(b"\xff\xd8\xff") and response.content == seed.feed_photo(photo_id)


@pytest.mark.parametrize("image_format,kind", [("JPEG", "image/jpeg"), ("WEBP", "image/webp")])
def test_format_uses_signature_even_with_misleading_filename_and_mime(client, parent, image_format, kind):
    data = BytesIO()
    Image.new("RGB", (20, 20)).save(data, image_format)
    own = post(client, parent, data=data.getvalue())
    result = client.get(own["photos"][0]["file_url"], headers=parent)
    assert result.status_code == 200 and result.headers["content-type"] == kind


def test_exact_five_mb_is_accepted_and_staff_can_view_org_child_photo(client, parent, teacher):
    data = seed.feed_png()
    padded = data + b"x" * (MAX_PHOTO_BYTES-len(data))
    own = post(client, parent, root=ORG, data=padded, tags=[[seed.CHILD]])
    # 정확히 5MB는 받아요. 저장본은 끝에 붙은 군더더기까지 정리된 파일이에요(#438).
    assert own["photos"][0]["size_bytes"] == len(media.clean(padded)) < MAX_PHOTO_BYTES
    for actor in (parent, teacher):
        assert client.get(own["photos"][0]["file_url"], headers=actor).content == media.clean(padded)
    assert own["photos"][0]["id"] in {p["id"] for p in client.get(ORG + "/albums", headers=teacher).json()["items"]}


def test_partial_disk_write_failure_cleans_saved_files_and_rolls_back_post(client, parent, monkeypatch, tmp_path, feed_backend):
    total = client.get(CLASS + "/posts", headers=parent).json()["total"]
    before = set(tmp_path.iterdir())
    original = media.save
    calls = 0
    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("[TEST] disk full")
        return original(*args, **kwargs)
    monkeypatch.setattr(media, "save", fail_second)
    err(create(client, parent, tags=[[], []]), 500, "INTERNAL_ERROR")
    assert set(tmp_path.iterdir()) == before
    assert client.get(CLASS + "/posts", headers=parent).json()["total"] == total


def test_delete_and_file_reads_concurrently_twenty_rounds(client, parent):
    with ThreadPoolExecutor(max_workers=5) as pool:
        for _ in range(20):
            own = post(client, parent, root=ORG)
            barrier = Barrier(5)
            def read():
                barrier.wait(timeout=10)
                result = client.get(own["photos"][0]["file_url"], headers=parent)
                assert result.status_code in (200, 404), result.text
                if result.status_code == 200:
                    assert result.content == seed.feed_png()
            def delete():
                barrier.wait(timeout=10)
                assert client.delete(f"{BASE}/posts/{own['id']}", headers=parent).status_code == 204
            futures = [pool.submit(read) for _ in range(4)] + [pool.submit(delete)]
            for future in futures:
                future.result(timeout=30)


@pytest.mark.parametrize("when", ["before-open", "after-open"])
def test_file_removed_at_open_boundary_is_404_or_complete_response(client, parent, monkeypatch, when):
    own = post(client, parent)
    photo = backend.feed.file(backend.users.get_user(seed.PARENT), UUID(own["photos"][0]["id"]))
    path = media.path(photo["storage_path"])
    original = Path.open
    def remove_at_open(self, *args, **kwargs):
        if self == path and when == "before-open":
            self.unlink()
        handle = original(self, *args, **kwargs)
        if self == path and when == "after-open":
            self.unlink()
        return handle
    monkeypatch.setattr(Path, "open", remove_at_open)
    response = client.get(own["photos"][0]["file_url"], headers=parent)
    if when == "before-open":
        err(response, 404, "NOT_FOUND")
    else:
        assert response.status_code == 200 and response.content == seed.feed_png()


def test_failed_delete_audit_preserves_post_photo_and_file(client, parent, monkeypatch, feed_backend):
    own = post(client, parent)
    original = backend.feed.record
    def fail_delete(*args, **kwargs):
        if "feed_post_deleted" in args:
            raise RuntimeError("[TEST] 이력 기록 실패")
        return original(*args, **kwargs)
    monkeypatch.setattr(backend.feed, "record", fail_delete)
    err(client.delete(f"{BASE}/posts/{own['id']}", headers=parent), 500, "INTERNAL_ERROR")
    assert client.get(f"{BASE}/posts/{own['id']}", headers=parent).json()["post"] == own
    assert client.get(own["photos"][0]["file_url"], headers=parent).content == seed.feed_png()
    assert not any(e["action"] == "feed_post_deleted" for e in audit(feed_backend))


@pytest.mark.parametrize("photo_count", [1, 2])
def test_disk_delete_failure_leaves_only_orphan_file_after_commit(
        client, parent, monkeypatch, caplog, feed_backend, photo_count):
    own = post(client, parent, tags=[[]] * photo_count)
    photos = [backend.feed.file(backend.users.get_user(seed.PARENT), UUID(p["id"])) for p in own["photos"]]
    paths = [media.path(p["storage_path"]) for p in photos]
    original = media.remove
    def fail_remove(name):
        if name == photos[0]["storage_path"]:
            raise OSError(f"[TEST] 지우기 실패 {paths[0]} token=test-secret")
        return original(name)
    monkeypatch.setattr(media, "remove", fail_remove)
    with caplog.at_level("WARNING", logger=backend.feed.__name__):
        response = client.delete(f"{BASE}/posts/{own['id']}", headers=parent)
    assert response.status_code == 204 and response.content == b""
    warnings = [r for r in caplog.records if r.name == backend.feed.__name__]
    assert [r.getMessage() for r in warnings] == [f"feed_photo_delete_failed photo_id={photos[0]['id']}"]
    assert warnings[0].levelname == "WARNING" and warnings[0].exc_info is None
    assert paths[0].is_file() and all(not p.exists() for p in paths[1:])
    err(client.get(f"{BASE}/posts/{own['id']}", headers=parent), 404, "NOT_FOUND")
    for photo in own["photos"]:
        err(client.get(photo["file_url"], headers=parent), 404, "NOT_FOUND")
    assert own["id"] not in {p["id"] for p in client.get(CLASS + "/posts", headers=parent).json()["items"]}
    album_ids = {p["id"] for p in client.get(CLASS + "/albums", headers=parent).json()["items"]}
    assert not album_ids.intersection(p["id"] for p in own["photos"])
    deleted = [e for e in audit(feed_backend) if e["action"] == "feed_post_deleted"]
    assert len(deleted) == 1 and deleted[0]["detail"]["post_id"] == own["id"]


def test_author_can_delete_after_losing_class_access(client, parent, feed_backend):
    own = post(client, parent)
    photo = backend.feed.file(backend.users.get_user(seed.PARENT), UUID(own["photos"][0]["id"]))
    path = media.path(photo["storage_path"])
    unlink(feed_backend, seed.CHILD, seed.PARENT)
    err(client.get(CLASS + "/posts", headers=parent), 403, "FORBIDDEN")
    assert client.delete(f"{BASE}/posts/{own['id']}", headers=parent).status_code == 204
    assert not path.exists()


def test_org_lane_closes_for_guardian_without_linked_child(client, parent, teacher, feed_backend):
    own = post(client, teacher, root=ORG)
    assert client.get(ORG + "/posts", headers=parent).status_code == 200
    unlink(feed_backend, seed.CHILD, seed.PARENT)  # parent01은 하늘이 하나만 연결돼 있었어요.
    headers = {**parent, "X-Request-ID": "t54-unlinked"}
    before = len(audit(feed_backend))
    for path in (ORG + "/posts", ORG + "/albums", f"{BASE}/posts/{own['id']}", own["photos"][0]["file_url"]):
        err(client.get(path, headers=headers), 403, "FORBIDDEN")
    err(create(client, headers, root=ORG), 403, "FORBIDDEN")
    denied = audit(feed_backend)[before:]
    assert len(denied) == 5 and all(e["action"] == "permission_denied" for e in denied)
    assert all(e["detail"]["trace_id"] == "t54-unlinked" for e in denied)


@pytest.mark.parametrize("actor", ["teacher", "parent_other"])
def test_unauthorized_invalid_upload_does_not_read_body(client, actor, request, monkeypatch, feed_backend):
    from starlette.requests import Request
    headers = request.getfixturevalue(actor)
    if actor == "parent_other":
        unlink(feed_backend, seed.demo_id("503"), seed.PARENT_OTHER)
    async def unread(self):
        pytest.fail("[TEST] 권한 없는 업로드 몸통을 읽었어요")
        yield b""
    monkeypatch.setattr(Request, "stream", unread)
    before = len(audit(feed_backend))
    err(create(client, headers, data=b"invalid"), 403, "FORBIDDEN")
    assert [e["action"] for e in audit(feed_backend)[before:]] == ["permission_denied"]


@pytest.mark.parametrize("root", [CLASS, ORG])
def test_large_content_length_is_413_without_reading_body(client, parent, monkeypatch, root):
    from starlette.requests import Request
    async def unread(self):
        pytest.fail("[TEST] Content-Length가 큰 몸통을 읽었어요")
        yield b""
    monkeypatch.setattr(Request, "stream", unread)
    err(client.post(root + "/posts", headers={**parent, "Content-Length": str(MAX_POST_BYTES + 1)},
                    content=b"unused"), 413, "VALIDATION_FAILED")


@pytest.mark.parametrize("length", [None, "1"])
def test_streamed_body_limit_closes_temporary_files(client, parent, monkeypatch, length):
    import asyncio
    import httpx
    import starlette.formparsers as parser
    from app.main import app
    opened = []
    original = parser.SpooledTemporaryFile
    def track(*args, **kwargs):
        handle = original(*args, **kwargs)
        opened.append(handle)
        return handle
    monkeypatch.setattr(parser, "SpooledTemporaryFile", track)
    sent = 0
    async def content():
        nonlocal sent
        yield (b'--test\r\nContent-Disposition: form-data; name="files"; filename="virtual.png"\r\n'
               b'Content-Type: image/png\r\n\r\n' + seed.feed_png())
        for _ in range(100):
            sent += 1
            yield b"x" * (1024 * 1024)
        pytest.fail("[TEST] 상한 뒤 몸통도 전부 읽었어요")
    async def send():
        headers = {**parent, "Content-Type": "multipart/form-data; boundary=test"}
        if length is not None:
            headers["Content-Length"] = length
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as http:
            return await http.post(CLASS + "/posts", headers=headers, content=content())
    err(asyncio.run(send()), 413, "VALIDATION_FAILED")
    assert sent == 51 and opened and all(handle.closed for handle in opened)


def test_mock_reset_removes_only_mock_files(client, parent, feed_backend):
    own = post(client, parent)
    photo = backend.feed.file(backend.users.get_user(seed.PARENT), UUID(own["photos"][0]["id"]))
    path = media.path(photo["storage_path"])
    marker = media.save(seed.feed_png(), media.inspect(seed.feed_png()))
    mock_orphan = media.save(seed.feed_png(), media.inspect(seed.feed_png()), mock=True)
    store.reset()
    assert media.path(marker).is_file() and not media.path(mock_orphan).exists()
    assert path.exists() is (feed_backend == "db")
    assert {p.name for p in media.path("mock").iterdir()} == {f"{p[0]}.jpg" for p in seed.FEED_PHOTOS}


NEIGHBORHOOD = BASE + "/feed/neighborhood"


def share(client, actor, post_id, value=True):
    return client.patch(f"{BASE}/posts/{post_id}/neighborhood", headers=actor, json={"share_neighborhood": value})


def neighbor(client):
    response = client.post(BASE + "/auth/login", json={"login_id": "neighbor01", "password": seed.DEMO_PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_neighborhood_author_toggle_permissions_and_audit(client, parent, parent_other, teacher, director, feed_backend):
    own = post(client, parent, root=ORG)
    assert own["share_neighborhood"] is False
    before = len(audit(feed_backend))
    for value in (True, True, False):
        result = share(client, parent, own["id"], value)
        assert result.status_code == 200 and result.json()["post"]["share_neighborhood"] is value
        assert result.json()["notice"] == ("같은 동네 다른 원 학부모에게 이 글과 사진이 보여요." if value else None)
    assert [e["action"] for e in audit(feed_backend)[before:]] == ["neighborhood_shared", "neighborhood_unshared"]
    err(share(client, parent_other, own["id"]), 403, "FORBIDDEN")
    for actor in (teacher, director):
        staff = post(client, actor, root=ORG)
        err(share(client, actor, staff["id"]), 422, "VALIDATION_FAILED")
        err(share(client, parent, staff["id"]), 422, "VALIDATION_FAILED")
    err(share(client, parent, post(client, parent)["id"]), 422, "VALIDATION_FAILED")
    err(share(client, parent, uuid4()), 404, "NOT_FOUND")
    err(share(client, neighbor(client), own["id"]), 404, "NOT_FOUND")
    err(share(client, {}, own["id"]), 401, "UNAUTHENTICATED")
    for value in ("true", 1, None):
        err(share(client, parent, own["id"], value), 422, "VALIDATION_FAILED")


def test_neighborhood_regions_roles_and_current_connections(client, parent, teacher, director, feed_backend):
    assert client.get(NEIGHBORHOOD, headers=parent).json()["total"] == 2
    err(client.get(NEIGHBORHOOD), 401, "UNAUTHENTICATED")
    for actor in (teacher, director):
        err(client.get(NEIGHBORHOOD, headers=actor), 403, "FORBIDDEN")
    for region in (None, "", "  ", "\t\n", "[TEST] 다른 동네", seed.NEIGHBORHOOD_REGION):
        other_region = region if not region or not region.strip() else seed.NEIGHBORHOOD_REGION
        if feed_backend == "mock":
            store.state().organizations[seed.ORG]["region"] = region
            store.state().organizations[seed.NEIGHBORHOOD_ORG]["region"] = other_region
        else:
            with transaction() as connection:
                connection.execute(text("UPDATE organizations SET region=:region WHERE id=:org"),
                                   [{"org": seed.ORG, "region": region},
                                    {"org": seed.NEIGHBORHOOD_ORG, "region": other_region}])
        assert client.get(NEIGHBORHOOD, headers=parent).json()["total"] == (2 if region == seed.NEIGHBORHOOD_REGION else 0)
    unlink(feed_backend, seed.CHILD, seed.PARENT)
    err(client.get(NEIGHBORHOOD, headers=parent), 403, "FORBIDDEN")
    err(share(client, parent, seed.demo_id("e05"), False), 403, "FORBIDDEN")


def test_neighborhood_privacy_pagination_and_foreign_files(client, parent, feed_backend):
    peer = neighbor(client)
    rows = client.get(NEIGHBORHOOD, headers=parent, params={"size": 1, "sort": "created_at"}).json()
    assert (rows["total"], rows["page"], rows["size"]) == (2, 1, 1)
    assert rows["items"][0]["id"] == str(seed.demo_id("e06"))
    assert client.get(NEIGHBORHOOD, headers=parent, params={"page": 2, "size": 1}).json()["items"] == rows["items"]
    assert client.get(NEIGHBORHOOD, headers=parent, params={"page": 10**30}).json()["items"] == []
    for params in ({"page": 0}, {"size": 101}, {"sort": "bad"}):
        err(client.get(NEIGHBORHOOD, headers=parent, params=params), 422, "VALIDATION_FAILED")
    own = post(client, parent, root=ORG, tags=[[seed.CHILD]], body="[TEST] 하늘 이름은 본문 그대로예요.")
    assert share(client, parent, own["id"]).status_code == 200
    items = client.get(NEIGHBORHOOD, headers=peer).json()["items"]
    assert {p["id"] for p in items} == {own["id"], str(seed.demo_id("e05"))}
    assert all(set(p) == {"id", "body", "created_at", "author_label", "photos", "like_count", "liked_by_me", "comment_count"} for p in items)
    assert all(p["author_label"] == "가상 햇살유치원 학부모" for p in items)
    assert next(p for p in items if p["id"] == own["id"])["body"] == own["body"]
    assert next(p for p in items if p["id"] == own["id"])["photos"] == own["photos"]
    for path in (f"{BASE}/posts/{own['id']}", ORG + "/albums"):
        err(client.get(path, headers=peer), 404, "NOT_FOUND")
    err(client.patch(f"{BASE}/posts/{own['id']}", headers=peer, json={"status": "hidden"}), 404, "NOT_FOUND")


def test_neighborhood_unshare_hide_and_delete_remove_shared_posts(client, parent, director, feed_backend):
    peer = neighbor(client)
    initial = client.get(NEIGHBORHOOD, headers=peer).json()["total"]
    for action in ("unshare", "hide", "delete"):
        own = post(client, parent, root=ORG)
        assert share(client, parent, own["id"]).status_code == 200
        assert client.get(NEIGHBORHOOD, headers=peer).json()["total"] == initial + 1
        assert client.get(own["photos"][0]["file_url"], headers=peer).status_code == 200
        if action == "unshare":
            assert share(client, parent, own["id"], False).status_code == 200
        elif action == "hide":
            assert client.patch(f"{BASE}/posts/{own['id']}", headers=director, json={"status": "hidden"}).status_code == 200
            err(share(client, parent, own["id"]), 404, "NOT_FOUND")
        else:
            err(client.delete(f"{BASE}/posts/{own['id']}", headers=peer), 404, "NOT_FOUND")
            assert client.delete(f"{BASE}/posts/{own['id']}", headers=parent).status_code == 204
        assert client.get(NEIGHBORHOOD, headers=peer).json()["total"] == initial
        err(client.get(own["photos"][0]["file_url"], headers=peer), 404, "NOT_FOUND")


def test_optional_switch_off_closes_already_shared_neighborhood_posts(client, parent, parent_other, monkeypatch,
                                                                     feed_backend):
    # 선택 기능을 끄면 이미 동네 공개한 글도 다른 반·다른 원에 열리지 않아요(#442 영민 리뷰).
    peer = neighbor(client)
    own = post(client, parent_other, root=ORG, tags=[[seed.CHILD_OTHER], []])
    assert share(client, parent_other, own["id"]).status_code == 200
    photo_access(client, parent, ORG, own, {p["id"] for p in own["photos"]})
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=False))
    photo_access(client, parent, ORG, own, {own["photos"][1]["id"]})
    for photo in own["photos"]:
        err(client.get(photo["file_url"], headers=peer), 404, "NOT_FOUND")
    err(client.put(f"{BASE}/posts/{own['id']}/like", headers=peer), 404, "NOT_FOUND")
    err(client.get(f"{BASE}/posts/{own['id']}/comments", headers=peer), 404, "NOT_FOUND")
    err(client.post(f"{BASE}/posts/{own['id']}/comments", headers=peer, json={"body": "[TEST] 댓글"}), 404, "NOT_FOUND")
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=True))
    assert client.put(f"{BASE}/posts/{own['id']}/like", headers=peer).status_code == 200


def test_neighborhood_sharing_shows_other_class_photos_and_unsharing_hides_them(client, parent, parent_other):
    peer = neighbor(client)
    own = post(client, parent_other, root=ORG, tags=[[seed.CHILD_OTHER], []])
    photo_access(client, parent, ORG, own, {own["photos"][1]["id"]})
    assert share(client, parent_other, own["id"]).status_code == 200
    photo_access(client, parent, ORG, own, {p["id"] for p in own["photos"]})
    visible = next(p for p in client.get(NEIGHBORHOOD, headers=peer).json()["items"] if p["id"] == own["id"])
    assert visible["photos"] == own["photos"]
    for photo in own["photos"]:
        response = client.get(photo["file_url"], headers=peer)
        assert response.status_code == 200 and response.content == seed.feed_png()
    assert share(client, parent_other, own["id"], False).status_code == 200
    photo_access(client, parent, ORG, own, {own["photos"][1]["id"]})
    for photo in own["photos"]:
        err(client.get(photo["file_url"], headers=peer), 404, "NOT_FOUND")


def neighborhood_consent(mode, user_id, on):
    """[TEST] 지금 약관 판의 동네 공개 동의를 넣거나 빼요(시드 보호자는 넣은 채로 시작해요). 빼면 새 약관에 아직 동의하지 않은 보호자와 같아요."""
    org = backend.users.get_user(user_id).org_id
    if mode == "mock":
        key = (org, user_id, "neighborhood_share", CONSENT_VERSION)
        if on:
            store.state().consents.setdefault(key, store.now())
        else:
            store.state().consents.pop(key, None)
        return
    with transaction() as connection:
        if on:
            connection.execute(text("""INSERT INTO user_consents(org_id,user_id,item,terms_version)
                VALUES (:org,:user,'neighborhood_share',:version) ON CONFLICT DO NOTHING"""),
                {"org": org, "user": user_id, "version": CONSENT_VERSION})
        else:
            connection.execute(text("""DELETE FROM user_consents
                WHERE user_id=:user AND item='neighborhood_share' AND terms_version=:version"""),
                {"user": user_id, "version": CONSENT_VERSION})


def test_neighborhood_photos_need_consent_of_tagged_childs_guardian(client, parent, parent_other, feed_backend):
    peer = neighbor(client)
    # 남의 아이·내 아이·아무도 표시 안 한 사진을 한 글에 올리고 동네 공개를 켜요.
    own = post(client, parent, root=ORG, tags=[[seed.CHILD_OTHER], [seed.CHILD], []])
    other, mine, untagged = (p["id"] for p in own["photos"])
    assert share(client, parent, own["id"]).status_code == 200

    def shown():
        item = next(p for p in client.get(NEIGHBORHOOD, headers=peer).json()["items"] if p["id"] == own["id"])
        return [p["id"] for p in item["photos"]]

    assert shown() == [other, mine, untagged]
    # 그 아이 보호자의 지금 판 동네 공개 동의가 없으면 그 아이가 표시된 사진만 바로 빠져요.
    neighborhood_consent(feed_backend, seed.PARENT_OTHER, False)
    assert shown() == [mine, untagged]
    err(client.get(own["photos"][0]["file_url"], headers=peer), 404, "NOT_FOUND")
    for photo in own["photos"][1:]:
        assert client.get(photo["file_url"], headers=peer).status_code == 200
    # 글쓴이의 동의가 없어도 자기 아이 사진은 스스로 공개한 것이라 그대로 나가요.
    neighborhood_consent(feed_backend, seed.PARENT, False)
    assert shown() == [mine, untagged]
    # 동의가 다시 생기면 바로 돌아와요.
    neighborhood_consent(feed_backend, seed.PARENT_OTHER, True)
    assert shown() == [other, mine, untagged]
    # 글쓴이가 그 아이의 보호자가 아니게 되면, 남은 보호자의 동의가 없는 사진은 빠져요.
    unlink(feed_backend, seed.CHILD, seed.PARENT)
    assert shown() == [other, untagged]
    err(client.get(own["photos"][1]["file_url"], headers=peer), 404, "NOT_FOUND")


def test_shared_post_opens_other_class_photos_only_with_consent():
    from app.core import feed as rules
    viewer = SimpleNamespace(id=uuid4(), role="parent")
    author, guardian = uuid4(), uuid4()
    child, classroom = uuid4(), uuid4()
    post_row = {"author_id": author, "share_neighborhood": True, "lane": "org"}
    photo = {"child_ids": [child]}

    def children(ok, guardians):
        return {child: {"classroom_id": classroom, "guardian_ids": guardians, "neighborhood_ok": ok}}

    # 다른 반 보호자에게는 그 아이 보호자가 동의했거나 글쓴이 자녀일 때만 열려요.
    assert rules.visible(viewer, post_row, photo, children(True, [guardian])) is True
    assert rules.visible(viewer, post_row, photo, children(False, [guardian])) is False
    assert rules.visible(viewer, post_row, photo, children(False, [author])) is True
    assert rules.visible(viewer, post_row, {"child_ids": []}, children(False, [guardian])) is True
    # 동의 여부를 모르는 목록(값 없음)은 닫힌 쪽으로 봐요.
    assert rules.visible(viewer, post_row, photo, {child: {"classroom_id": classroom, "guardian_ids": [guardian]}}) is False


def test_neighborhood_photo_file_requires_same_region_linked_parent(client, parent, teacher, director, feed_backend):
    peer = neighbor(client)
    peer_org = f"{BASE}/organizations/{seed.NEIGHBORHOOD_ORG}"
    own = post(client, peer, root=peer_org, tags=[[seed.NEIGHBORHOOD_CHILD], []])
    urls = [p["file_url"] for p in own["photos"]]
    for url in urls:
        err(client.get(url, headers=parent), 404, "NOT_FOUND")
    assert share(client, peer, own["id"]).status_code == 200
    for url in urls:
        err(client.get(url), 401, "UNAUTHENTICATED")
        for actor in (teacher, director):
            err(client.get(url, headers=actor), 404, "NOT_FOUND")
    for region in (None, "", " \t\n", "[TEST] 다른 동네", seed.NEIGHBORHOOD_REGION):
        if feed_backend == "mock":
            store.state().organizations[seed.ORG]["region"] = region
        else:
            with transaction() as connection:
                connection.execute(text("UPDATE organizations SET region=:region WHERE id=:org"),
                                   {"org": seed.ORG, "region": region})
        for url in urls:
            assert client.get(url, headers=parent).status_code == (200 if region == seed.NEIGHBORHOOD_REGION else 404)
    unlink(feed_backend, seed.CHILD, seed.PARENT)
    for url in urls:
        err(client.get(url, headers=parent), 404, "NOT_FOUND")
        assert client.get(url, headers=peer).status_code == 200


def test_neighborhood_seed_is_symmetric_and_keeps_changes(client, parent, director, feed_backend):
    if feed_backend == "db":
        from db.seeds.demo import seed_demo
        with transaction() as connection:
            connection.execute(text("DELETE FROM feed_posts WHERE id=:id"), {"id": seed.demo_id("e05")})
            seed_demo(connection)
    assert client.get(NEIGHBORHOOD, headers=parent).json()["total"] == 2
    peer = neighbor(client)
    assert client.get(NEIGHBORHOOD, headers=peer).json()["total"] == 1
    shared = seed.demo_id("e05")
    assert share(client, parent, shared, False).status_code == 200
    assert client.patch(f"{BASE}/posts/{shared}", headers=director, json={"status": "hidden"}).status_code == 200
    if feed_backend == "db":
        with transaction() as connection:
            seed_demo(connection)
            assert connection.execute(text("SELECT share_neighborhood,status FROM feed_posts WHERE id=:id"),
                                      {"id": shared}).one() == (False, "hidden")
    assert client.get(NEIGHBORHOOD, headers=peer).json()["total"] == 0


VIDEO_CREATE = f"{BASE}/children/{seed.CHILD}/growth-videos"


@pytest.fixture
def video_queue(monkeypatch):
    from app.core import jobs
    captured, original = [], jobs.dispatch
    monkeypatch.setenv("GROWTH_VIDEO_TEST_SECONDS", "1")
    monkeypatch.setattr(jobs, "dispatch", lambda *args: captured.append(args[:2]))
    return captured, original


def video_row(video_id):
    with backend.growth_videos.session(seed.CHILD) as videos:
        return videos.get(UUID(str(video_id)))


def test_growth_video_permissions_minimum_and_recent_twelve_in_time_order(client, parent, parent_other, teacher,
                                                                        director, video_queue, feed_backend):
    err(client.post(VIDEO_CREATE), 401, "UNAUTHENTICATED")
    for actor in (parent_other, teacher, director):
        err(client.post(VIDEO_CREATE, headers=actor), 403, "FORBIDDEN")
    err(client.post(VIDEO_CREATE, headers=neighbor(client)), 404, "NOT_FOUND")
    err(client.post(f"{BASE}/children/{uuid4()}/growth-videos", headers=parent), 404, "NOT_FOUND")
    err(client.post(VIDEO_CREATE, headers=parent), 422, "VALIDATION_FAILED")
    first = post(client, parent, tags=[[seed.CHILD]] * 3)
    second = post(client, parent, root=ORG, tags=[[seed.CHILD]] * 10)
    post(client, parent, root=ORG, tags=[[]])
    result = client.post(VIDEO_CREATE, headers=parent)
    assert result.status_code == 202 and result.json()["status"] == "queued", result.text
    row = video_row(result.json()["id"])
    assert [str(p) for p in row["photo_ids"]] == [first["photos"][-2]["id"], first["photos"][-1]["id"],
                                                 *(p["id"] for p in second["photos"])]
    assert len(video_queue[0]) == 1 and "photo_ids" not in result.json() and "storage_path" not in result.json()
    unlink(feed_backend, seed.CHILD, seed.PARENT)
    err(client.post(VIDEO_CREATE, headers=parent), 403, "FORBIDDEN")


def test_growth_video_made_before_comes_back_for_the_child(client, parent, parent_other, video_queue, feed_backend):
    """[TEST] 화면을 나갔다 와도(다른 기기·새 창) 이미 만든 영상을 다시 찾아요. 다른 집은 못 봐요."""
    made_before = f"{BASE}/children/{seed.CHILD}/growth-videos"
    assert client.get(made_before, headers=parent).json() == {"items": []}
    post(client, parent, tags=[[seed.CHILD]] * 3)
    made = client.post(VIDEO_CREATE, headers=parent).json()
    assert [v["id"] for v in client.get(made_before, headers=parent).json()["items"]] == [made["id"]]
    err(client.get(made_before, headers=parent_other), 403, "FORBIDDEN")


def test_growth_video_concurrent_reuse_worker_dispatch_and_broker_failure(client, parent, video_queue,
                                                                       feed_backend, monkeypatch):
    from app import worker
    from app.core import growth_videos, jobs
    post(client, parent, tags=[[seed.CHILD]] * 3)
    user, barrier = backend.users.get_user(seed.PARENT), Barrier(4)
    def submit(_):
        barrier.wait(timeout=10)
        return growth_videos.create(user, seed.CHILD)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(submit, range(4)))
    video_id = rows[0][0]["id"]
    assert len({r[0]["id"] for r in rows}) == 1 and sum(r[1] for r in rows) == 1
    assert client.post(VIDEO_CREATE, headers=parent).json()["id"] == str(video_id) and not video_queue[0]
    with backend.growth_videos.session(seed.CHILD) as videos:
        row = videos.get(video_id)
        row["status"] = "running"
        videos.save(row)
    assert client.post(VIDEO_CREATE, headers=parent).json()["status"] == "running"
    monkeypatch.setattr(worker.growth_video, "apply_async", lambda **kw: (_ for _ in ()).throw(ConnectionError("[TEST] secret")))
    jobs.publish("growth_video", video_id)
    assert client.get(f"{BASE}/growth-videos/{video_id}", headers=parent).json()["status"] == "failed"
    assert "secret" not in client.get(f"{BASE}/growth-videos/{video_id}", headers=parent).text
    # 새 작업은 커밋된 ID만 큐에 보내요. 실제 브로커에는 접속하지 않아요.
    calls = []
    monkeypatch.setattr(worker.growth_video, "apply_async", lambda **kw: calls.append(kw))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, data_backend="db", run_in="worker"))
    monkeypatch.setattr(jobs, "dispatch", video_queue[1])
    result = client.post(VIDEO_CREATE, headers=parent)
    assert result.status_code == 202 and calls == [{"args": [result.json()["id"]], "retry": False}]
    monkeypatch.setattr(worker, "enabled", lambda: True)
    monkeypatch.setattr(growth_videos, "encode", lambda *args: (_ for _ in ()).throw(ValueError("[TEST] corrupt")))
    worker.growth_video.apply(args=[result.json()["id"]]).get()
    assert video_row(result.json()["id"])["status"] == "failed"
    assert not list(media.path("").rglob("*.mp4"))


@pytest.mark.parametrize("status", ["queued", "running"])
def test_growth_video_left_by_a_dead_worker_can_be_made_again(client, parent, video_queue, feed_backend, monkeypatch, status):
    from app.core import growth_videos
    post(client, parent, tags=[[seed.CHILD]] * 3)
    stuck = client.post(VIDEO_CREATE, headers=parent).json()["id"]
    with backend.growth_videos.session(seed.CHILD) as videos:
        videos.save(videos.get(UUID(stuck)) | {"status": status})
    url = f"{BASE}/growth-videos/{stuck}"
    assert client.get(url, headers=parent).json()["status"] == status
    assert client.post(VIDEO_CREATE, headers=parent).json()["id"] == stuck

    monkeypatch.setattr(growth_videos, "STUCK_AFTER", timedelta(0))
    # 상세를 열지 않고 바로 다시 눌러도 새 영상을 접수한다.
    again = client.post(VIDEO_CREATE, headers=parent)
    assert again.status_code == 202 and again.json()["id"] != stuck and again.json()["status"] == "queued"
    assert client.get(url, headers=parent).json()["status"] == "failed"
    assert [str(call[1]) for call in video_queue[0]] == [stuck, again.json()["id"]]

    # 보는 사람이 없으면 바꾸지 않아서, 오래 기다린 영상도 일꾼은 끝까지 만든다.
    monkeypatch.setattr(growth_videos, "encode", lambda paths, output: (output.parent.mkdir(parents=True, exist_ok=True),
                                                                        output.write_bytes(b"[TEST]")))
    growth_videos.run(again.json()["id"])
    assert video_row(again.json()["id"])["status"] == "done"


def test_growth_video_real_ffmpeg_private_file_and_other_guardian(client, parent, parent_other, teacher,
                                                               director, video_queue, feed_backend, monkeypatch):
    import subprocess
    import imageio_ffmpeg
    from app.core import jobs
    monkeypatch.setattr(jobs, "dispatch", video_queue[1])
    post(client, parent, tags=[[seed.CHILD]] * 3)
    result = client.post(VIDEO_CREATE, headers=parent)
    assert result.status_code == 202, result.text
    video_id = result.json()["id"]
    url = f"{BASE}/growth-videos/{video_id}"
    detail = client.get(url, headers=parent).json()
    assert detail["status"] == "done", detail
    file = client.get(detail["file_url"], headers=parent)
    assert file.status_code == 200 and b"ftyp" in file.content[:32]
    assert file.headers["content-type"] == "video/mp4" and file.headers["cache-control"] == "private, no-store"
    assert len(file.content) == detail["size_bytes"]
    path = media.path(video_row(video_id)["storage_path"])
    reader = imageio_ffmpeg.read_frames(str(path))
    metadata = next(reader)
    frames = list(reader)
    assert metadata["codec"] == "h264" and metadata["size"] == (1280, 720)
    expected_seconds = (len(video_row(video_id)["photo_ids"]) + 1) * 0.5
    assert metadata["duration"] == pytest.approx(expected_seconds, abs=0.05)
    assert len(frames) == pytest.approx(expected_seconds * 25, abs=1)
    probe = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-i", str(path), "-f", "null", "-"],
                           capture_output=True, text=True, check=True)
    assert "Audio:" not in probe.stderr
    for actor in (parent_other, teacher, director):
        err(client.get(url, headers=actor), 403, "FORBIDDEN")
        err(client.get(url + "/file", headers=actor), 403, "FORBIDDEN")
    for suffix in ("", "/file"):
        err(client.get(url + suffix), 401, "UNAUTHENTICATED")
        err(client.get(url + suffix, headers=neighbor(client)), 404, "NOT_FOUND")
    if feed_backend == "mock":
        store.state().children[seed.CHILD].guardian_ids.append(seed.PARENT_OTHER)
    else:
        with transaction() as connection:
            connection.execute(text("INSERT INTO child_guardians(child_id,org_id,user_id,relation) VALUES (:child,:org,:user,'other')"),
                               {"child": seed.CHILD, "org": seed.ORG, "user": seed.PARENT_OTHER})
    assert client.get(url + "/file", headers=parent_other).content == file.content
    unlink(feed_backend, seed.CHILD, seed.PARENT)
    err(client.get(url + "/file", headers=parent), 403, "FORBIDDEN")
    assert client.get(url, headers=parent_other).json()["status"] == "expired" and not path.exists()


@pytest.mark.parametrize("change", ["hidden", "deleted", "missing"])
def test_growth_video_rechecks_every_source_and_expires_queued_and_done(client, parent, parent_other, director,
                                                                     video_queue, feed_backend, monkeypatch, change):
    from app.core import growth_videos
    own = post(client, parent_other, root=ORG, tags=[[seed.CHILD]] * 3)
    video_id = client.post(VIDEO_CREATE, headers=parent).json()["id"]
    monkeypatch.setattr(growth_videos, "encode", lambda paths, output: (output.parent.mkdir(parents=True, exist_ok=True),
                                                                     output.write_bytes(b"[TEST] video")))
    growth_videos.run(video_id)
    path = media.path(video_row(video_id)["storage_path"])
    assert path.exists()
    queued = client.post(VIDEO_CREATE, headers=parent).json()["id"]
    if change == "hidden":
        assert client.patch(f"{BASE}/posts/{own['id']}", headers=director, json={"status": "hidden"}).status_code == 200
    elif change == "deleted":
        assert client.delete(f"{BASE}/posts/{own['id']}", headers=parent_other).status_code == 204
    else:
        photo = backend.feed.file(backend.users.get_user(seed.PARENT), UUID(own["photos"][0]["id"]))
        media.remove(photo["storage_path"])
    url = f"{BASE}/growth-videos/{video_id}"
    assert client.get(url + "/file", headers=parent).status_code == 404
    detail = client.get(url, headers=parent).json()
    assert detail["status"] == "expired" and detail["file_url"] is None and detail["error"] == growth_videos.EXPIRED
    assert not path.exists() and client.get(url, headers=parent).json() == detail
    growth_videos.run(queued)
    assert video_row(queued)["status"] == "expired"


def test_growth_video_withdrawal_removes_finished_queued_and_inflight_files(client, parent, video_queue,
                                                                         feed_backend, monkeypatch):
    from app.core import growth_videos
    from app.maintenance import withdraw_child
    post(client, parent, tags=[[seed.CHILD]] * 3)
    monkeypatch.setattr(growth_videos, "encode", lambda paths, output: (output.parent.mkdir(parents=True, exist_ok=True),
                                                                     output.write_bytes(b"[TEST] video")))
    done = client.post(VIDEO_CREATE, headers=parent).json()["id"]
    growth_videos.run(done)
    path = media.path(video_row(done)["storage_path"])
    running = client.post(VIDEO_CREATE, headers=parent).json()["id"]
    def withdraw_during_render(paths, output):
        output.write_bytes(b"[TEST] incomplete")
        if feed_backend == "db":
            assert len(withdraw_child.withdraw(seed.CHILD)["growth_video_ids"]) == 2
            assert path.exists() and video_row(done)["status"] == "done"
            withdraw_child.withdraw(seed.CHILD, apply=True)
            assert not withdraw_child.pending(withdraw_child.withdraw(seed.CHILD, apply=True))
        else:
            # DB 유지보수의 같은 영상 삭제 훅을 모의 저장소에도 적용해요.
            names = backend.growth_videos.delete_child(None, seed.CHILD)
            withdraw_child.remove_files([name for name in names if name])
            store.state().children[seed.CHILD].guardian_ids.clear()
    monkeypatch.setattr(growth_videos, "encode", withdraw_during_render)
    growth_videos.run(running)
    assert video_row(done) is None and video_row(running) is None and not path.exists()
    assert not list(media.path("").rglob("*.mp4"))
    for video_id in (done, running):
        err(client.get(f"{BASE}/growth-videos/{video_id}", headers=parent), 404, "NOT_FOUND")
    growth_videos.run(running)


def add_comment(client, actor, post_id, body="[TEST] 함께 읽었어요"):
    response = client.post(f"{BASE}/posts/{post_id}/comments", headers=actor, json={"body": body})
    assert response.status_code == 201, response.text
    return response.json()["comment"]


def test_feed_likes_are_idempotent_and_counts_follow_each_view(client, parent, parent_other):
    peer = neighbor(client)
    for root in (CLASS, ORG):
        own = post(client, parent, root=root)
        path = f"{BASE}/posts/{own['id']}/like"
        assert (own["like_count"], own["liked_by_me"], own["comment_count"]) == (0, False, 0)
        for actor, count in ((parent, 1), (parent, 1), (parent_other, 2)):
            response = client.put(path, headers=actor)
            assert response.status_code == 200 and response.json() == {
                "like_count": count, "liked_by_me": True, "comment_count": 0}
        add_comment(client, parent, own["id"])
        detail = client.get(f"{BASE}/posts/{own['id']}", headers=parent).json()["post"]
        listed = next(p for p in client.get(root + "/posts", headers=parent).json()["items"] if p["id"] == own["id"])
        assert listed == detail and (detail["like_count"], detail["comment_count"]) == (2, 1)
        if root == ORG:
            share(client, parent, own["id"])
            assert client.put(path, headers=peer).json()["like_count"] == 3
            shared = next(p for p in client.get(NEIGHBORHOOD, headers=peer).json()["items"] if p["id"] == own["id"])
            assert (shared["like_count"], shared["liked_by_me"], shared["comment_count"]) == (3, True, 1)
        for _ in range(2):
            response = client.delete(path, headers=parent)
            assert response.status_code == 200 and response.json()["liked_by_me"] is False
            assert response.json()["like_count"] == (2 if root == ORG else 1)


def test_feed_comments_names_pagination_validation_and_author_notice(client, parent, parent_other):
    peer = neighbor(client)
    own = post(client, parent, root=ORG)
    share(client, parent, own["id"])
    path = f"{BASE}/posts/{own['id']}/comments"
    first = add_comment(client, parent, own["id"])
    assert not [n for n in client.get(BASE + "/notifications", headers=parent).json()["items"] if n["kind"] == "feed_comment"]
    second = add_comment(client, peer, own["id"])
    third = add_comment(client, parent_other, own["id"], "가" * 1000)
    rows = client.get(path, headers=parent).json()
    assert [c["id"] for c in rows["items"]] == [first["id"], second["id"], third["id"]]
    assert [c["author_label"] for c in rows["items"]] == ["나", seed.NEIGHBORHOOD_NAME + " 학부모", "가상 햇살유치원 학부모"]
    foreign = client.get(path, headers=peer).json()["items"]
    assert [c["author_label"] for c in foreign[:2]] == ["가상 햇살유치원 학부모", "나"]
    assert all(set(c) == {"id", "post_id", "body", "created_at", "author_label", "can_delete", "parent_id",
                          "reply_to_label", "like_count", "liked_by_me", "deleted"} for c in foreign)
    page = client.get(path, headers=parent, params={"page": 2, "size": 1}).json()
    assert page["total"] == 3 and page["items"] == [rows["items"][1]]
    assert client.get(path, headers=peer, params={"page": 10**30}).json()["items"] == []
    for body in ("", " \t\n", "가" * 1001, None):
        err(client.post(path, headers=peer, json={"body": body}), 422, "VALIDATION_FAILED")
    for params in ({"page": 0}, {"size": 101}):
        err(client.get(path, headers=peer, params=params), 422, "VALIDATION_FAILED")
    notices = [n for n in client.get(BASE + "/notifications", headers=parent).json()["items"] if n["kind"] == "feed_comment"]
    assert len(notices) == 2
    assert all(n["title"] == "새 댓글이 달렸어요" and n["body"] is None
               and n["subject_type"] == "feed_post" and n["subject_id"] == own["id"] for n in notices)
    assert not [n for n in client.get(BASE + "/notifications", headers=peer).json()["items"] if n["kind"] == "feed_comment"]


def private_names(mode, org_id):
    """[TEST] 다른 원에 나가면 안 되는 말: 그 원 아이 이름과 보호자 이름(보호자 이름엔 아이 이름이 들어 있어요)."""
    if mode == "mock":
        state = store.state()
        names = [c.display_name for c in state.children.values() if c.org_id == org_id]
        names += [u.display_name for u in state.users.values() if u.role == "parent" and u.org_id == org_id]
    else:
        with transaction() as connection:
            names = list(connection.scalars(text("SELECT display_name FROM children WHERE org_id=:org UNION "
                "SELECT display_name FROM users WHERE role='parent' AND org_id=:org"), {"org": org_id}))
    return {n for n in names if n}


def test_neighborhood_responses_carry_no_child_or_guardian_names(client, parent, parent_other, feed_backend):
    peer = neighbor(client)
    own = post(client, parent, root=ORG)
    share(client, parent, own["id"])
    path = f"{BASE}/posts/{own['id']}/comments"
    mine = [add_comment(client, a, own["id"])["author_label"] for a in (parent, parent_other, peer)]
    texts = [client.put(f"{BASE}/posts/{own['id']}/like", headers=peer).text]
    texts += [client.get(u, headers=peer).text for u in (path, NEIGHBORHOOD, BASE + "/notifications")]
    names = private_names(feed_backend, seed.ORG)
    assert names and not [n for n in names for t in texts if n in t]  # 다른 원이 받는 응답 전체에 0개
    org_label, peer_label = "가상 햇살유치원 학부모", seed.NEIGHBORHOOD_NAME + " 학부모"
    labels = lambda actor: [c["author_label"] for c in client.get(path, headers=actor).json()["items"]]
    assert mine == ["나", "나", "나"]  # 댓글 쓰기 응답은 본인에게 '나'
    assert labels(parent) == ["나", org_label, peer_label]  # 동네에 걸린 글이면 같은 원끼리도 이름 대신 원 이름
    assert labels(parent_other) == [org_label, "나", peer_label]
    assert labels(peer) == [org_label, org_label, "나"]


def reply(client, actor, comment, body="[TEST] 답글"):
    response = client.post(f"{BASE}/posts/{comment['post_id']}/comments", headers=actor,
                           json={"body": body, "reply_to": comment["id"]})
    assert response.status_code == 201, response.text
    return response.json()["comment"]


def comment_notes(client, actor):
    return [n["body"] for n in client.get(BASE + "/notifications", headers=actor).json()["items"] if n["kind"] == "feed_comment"]


def test_replies_stay_one_level_under_their_comment(client, parent, parent_other, teacher):
    own = post(client, teacher, root=ORG)
    path = f"{BASE}/posts/{own['id']}/comments"
    first, second = add_comment(client, parent, own["id"], "[TEST] 1"), add_comment(client, teacher, own["id"], "[TEST] 2")
    one = reply(client, parent_other, first, "[TEST] 1-1")
    deep = reply(client, teacher, one, "[TEST] 1-2")
    late = add_comment(client, parent, own["id"], "[TEST] 3")
    assert (one["parent_id"], one["reply_to_label"]) == (first["id"], None)
    assert (deep["parent_id"], deep["reply_to_label"]) == (first["id"], one["author_label"])  # 같은 원댓글 밑, 받은 사람 이름
    rows = client.get(path, headers=parent).json()
    # 답글을 모르는 옛 앱은 이 순서대로 한 줄씩 보여요. 답글이 답한 댓글 바로 밑에 와요.
    assert [c["id"] for c in rows["items"]] == [c["id"] for c in (first, one, deep, second, late)] and rows["total"] == 5
    pages = [client.get(path, headers=parent, params={"size": 2, "page": n}).json()["items"] for n in (1, 2, 3)]
    assert sum(pages, []) == rows["items"]
    assert client.get(f"{BASE}/posts/{own['id']}", headers=parent).json()["post"]["comment_count"] == 5


def test_deleted_comment_keeps_its_place_only_while_replies_remain(client, parent, parent_other, teacher):
    own = post(client, teacher, root=ORG)
    path = f"{BASE}/posts/{own['id']}/comments"
    first = add_comment(client, parent, own["id"], "[TEST] 지울 말")
    one, two = reply(client, parent_other, first), reply(client, teacher, first)
    client.put(f"{BASE}/comments/{first['id']}/like", headers=teacher)
    assert client.delete(f"{BASE}/comments/{first['id']}", headers=parent).status_code == 204
    seat, *rest = client.get(path, headers=parent).json()["items"]
    assert seat["deleted"] and seat["body"] == "지운 댓글이에요" and seat["author_label"] == ""
    assert (seat["like_count"], seat["liked_by_me"], seat["can_delete"]) == (0, False, False)
    assert [c["id"] for c in rest] == [one["id"], two["id"]]
    count = lambda: client.get(f"{BASE}/posts/{own['id']}", headers=parent).json()["post"]["comment_count"]
    assert count() == 2  # 지운 자리는 안 세요.
    err(client.post(path, headers=parent, json={"body": "[TEST]", "reply_to": first["id"]}), 404, "NOT_FOUND")
    err(client.put(f"{BASE}/comments/{first['id']}/like", headers=parent), 404, "NOT_FOUND")
    assert reply(client, parent, two)["parent_id"] == first["id"]  # 남은 답글에는 이어 쓸 수 있어요.
    for c in client.get(path, headers=teacher).json()["items"][1:]:
        author = next(a for a in (parent, parent_other, teacher) if any(
            i["id"] == c["id"] and i["can_delete"] for i in client.get(path, headers=a).json()["items"]))
        assert client.delete(f"{BASE}/comments/{c['id']}", headers=author).status_code == 204
    assert client.get(path, headers=parent).json()["items"] == [] and count() == 0


def test_comment_hearts_count_once_and_leave_no_notice(client, parent, parent_other, teacher, notification_daytime):
    own = post(client, teacher, root=ORG)
    c = reply(client, teacher, add_comment(client, parent, own["id"]))
    path, before = f"{BASE}/comments/{c['id']}/like", len(comment_notes(client, teacher))
    for actor, total in ((parent, 1), (parent, 1), (parent_other, 2)):
        response = client.put(path, headers=actor)
        assert response.status_code == 200 and response.json() == {"like_count": total, "liked_by_me": True}
    row = client.get(f"{BASE}/posts/{own['id']}/comments", headers=teacher).json()["items"][1]
    assert (row["like_count"], row["liked_by_me"]) == (2, False)
    for _ in range(2):
        assert client.delete(path, headers=parent).json() == {"like_count": 1, "liked_by_me": False}
    assert client.get(f"{BASE}/posts/{own['id']}", headers=parent).json()["post"]["like_count"] == 0
    assert len(comment_notes(client, teacher)) == before


def test_replies_and_hearts_follow_the_posts_own_access(client, parent, teacher, director):
    mine = add_comment(client, parent, post(client, parent)["id"])  # 별빛반 글
    peer = neighbor(client)
    sun = next(u["id"] for u in seed.USERS if u["login_id"] == "parent-c5-01")  # 햇님반에만 아이가 있는 보호자
    sun = {"Authorization": "Bearer " + issue_token(backend.users.get_user(sun))}
    for actor, code, name in ((sun, 403, "FORBIDDEN"), (teacher, 403, "FORBIDDEN"),
                              (director, 403, "FORBIDDEN"), (peer, 404, "NOT_FOUND")):
        err(client.post(f"{BASE}/posts/{mine['post_id']}/comments", headers=actor,
                        json={"body": "[TEST]", "reply_to": mine["id"]}), code, name)
        for method in (client.put, client.delete):
            err(method(f"{BASE}/comments/{mine['id']}/like", headers=actor), code, name)
    # 볼 수 있는 글에 쓰더라도 다른 글의 댓글은 가리킬 수 없어요.
    open_post = post(client, parent, root=ORG)
    err(client.post(f"{BASE}/posts/{open_post['id']}/comments", headers=parent,
                    json={"body": "[TEST]", "reply_to": mine["id"]}), 404, "NOT_FOUND")


def test_reply_notices_reach_each_person_once(client, parent, parent_other, teacher, director, notification_daytime):
    own = post(client, teacher, root=ORG)
    seen = {name: len(comment_notes(client, a)) for name, a in
            {"parent": parent, "other": parent_other, "teacher": teacher, "director": director}.items()}
    new = lambda name, actor: comment_notes(client, actor)[:len(comment_notes(client, actor)) - seen[name]]
    first = add_comment(client, parent, own["id"])
    one = reply(client, parent_other, first)
    reply(client, director, one)
    line = "내 댓글에 답글이 달렸어요"
    assert new("teacher", teacher) == [None, None, None]  # 글쓴이는 댓글마다 한 번
    assert new("parent", parent) == [line, line] and new("other", parent_other) == [line] and new("director", director) == []
    # 글쓴이가 원댓글도 썼으면 한 번만, 내 댓글에 내가 답하면 안 가요.
    mine = add_comment(client, teacher, own["id"])
    reply(client, teacher, mine)
    reply(client, parent, mine)
    assert new("teacher", teacher) == [line, None, None, None]
    # 지운 댓글의 주인에게는 안 가요.
    client.delete(f"{BASE}/comments/{first['id']}", headers=parent)
    reply(client, director, one)
    assert new("parent", parent) == [line, line] and new("other", parent_other) == [line, line]


def test_neighborhood_replies_hide_names_and_stop_after_unsharing(client, parent, parent_other, feed_backend):
    peer = neighbor(client)
    own = post(client, parent, root=ORG)
    share(client, parent, own["id"])
    asked = add_comment(client, peer, own["id"])
    answer = reply(client, parent_other, reply(client, parent, asked))
    assert answer["reply_to_label"] == "가상 햇살유치원 학부모"
    reply(client, peer, answer)
    seen = client.get(f"{BASE}/posts/{own['id']}/comments", headers=peer)
    assert not [n for n in private_names(feed_backend, seed.ORG) if n in seen.text]
    assert [c["reply_to_label"] for c in client.get(f"{BASE}/posts/{own['id']}/comments", headers=parent_other).json()["items"]] == [
        None, None, "가상 햇살유치원 학부모", "나"]
    count = len(comment_notes(client, peer))
    assert count == 2
    share(client, parent, own["id"], False)
    reply(client, parent_other, asked)
    assert len(comment_notes(client, peer)) == count  # 더는 못 여는 글이에요.
    client.delete(f"{BASE}/posts/{own['id']}", headers=parent)
    if feed_backend == "db":  # 글을 지우면 다른 원 사람이 쓴 말도 남기지 않아요.
        with transaction() as connection:
            assert set(connection.scalars(text("SELECT body FROM feed_comments WHERE post_id=:id"), {"id": own["id"]})) == {"(지운 글)"}


def test_feed_comment_delete_is_author_or_posts_director_only(client, parent, parent_other, teacher, director, feed_backend):
    peer = neighbor(client)
    own = post(client, parent, root=ORG)
    share(client, parent, own["id"])
    for deleter in (peer, director):
        c = add_comment(client, peer, own["id"])
        path = f"{BASE}/comments/{c['id']}"
        for actor in (parent, parent_other, teacher):
            err(client.delete(path, headers=actor), 403, "FORBIDDEN")
        rows = client.get(f"{BASE}/posts/{own['id']}/comments", headers=deleter).json()["items"]
        assert rows[0]["can_delete"] is True
        assert client.delete(path, headers=deleter).status_code == 204
        assert client.get(f"{BASE}/posts/{own['id']}/comments", headers=parent).json()["total"] == 0
        err(client.delete(path, headers=deleter), 404, "NOT_FOUND")
        if feed_backend == "mock":
            gone = store.state().feed_comments[UUID(c["id"])]
            assert gone["deleted_at"] and gone["body"] == "(지운 글)"  # 지운 댓글은 내용을 남기지 않는다
        else:
            with transaction() as connection:
                gone = connection.execute(text("SELECT deleted_at,body FROM feed_comments WHERE id=:id"),
                                          {"id": c["id"]}).one()
                assert gone.deleted_at and gone.body == "(지운 글)"
    foreign = post(client, peer, root=f"{BASE}/organizations/{seed.NEIGHBORHOOD_ORG}")
    share(client, peer, foreign["id"])
    c = add_comment(client, parent, foreign["id"])
    err(client.delete(f"{BASE}/comments/{c['id']}", headers=director), 404, "NOT_FOUND")


def test_feed_reactions_close_on_hidden_deleted_or_unshared_posts(client, parent, director):
    peer = neighbor(client)
    for action in ("hide", "delete", "unshare"):
        own = post(client, parent, root=ORG)
        share(client, parent, own["id"])
        c = add_comment(client, peer, own["id"])
        if action == "hide":
            client.patch(f"{BASE}/posts/{own['id']}", headers=director, json={"status": "hidden"})
        elif action == "delete":
            client.delete(f"{BASE}/posts/{own['id']}", headers=parent)
        else:
            share(client, parent, own["id"], False)
        for actor in ((peer,) if action == "unshare" else (parent, director, peer)):
            for method, path, kwargs in (
                ("put", f"/posts/{own['id']}/like", {}), ("delete", f"/posts/{own['id']}/like", {}),
                ("get", f"/posts/{own['id']}/comments", {}),
                ("post", f"/posts/{own['id']}/comments", {"json": {"body": "[TEST] 닫힌 글"}}),
                ("delete", f"/comments/{c['id']}", {}),
            ):
                err(getattr(client, method)(BASE + path, headers=actor, **kwargs), 404, "NOT_FOUND")


def test_feed_reactions_require_lane_or_current_neighborhood_access(client, parent, teacher, director, feed_backend):
    peer = neighbor(client)
    foreign = post(client, peer, root=f"{BASE}/organizations/{seed.NEIGHBORHOOD_ORG}")
    path = f"{BASE}/posts/{foreign['id']}"
    share(client, peer, foreign["id"])
    for actor, expected in (({}, 401), (teacher, 404), (director, 404)):
        for method, suffix, kwargs in (("put", "/like", {}), ("get", "/comments", {}),
                                       ("post", "/comments", {"json": {"body": "[TEST] 접근"}})):
            assert getattr(client, method)(path + suffix, headers=actor, **kwargs).status_code == expected
    for region in (None, "", " \t", "[TEST] 다른 동네"):
        if feed_backend == "mock":
            store.state().organizations[seed.ORG]["region"] = region
        else:
            with transaction() as connection:
                connection.execute(text("UPDATE organizations SET region=:r WHERE id=:org"), {"r": region, "org": seed.ORG})
        assert client.put(path + "/like", headers=parent).status_code == 404
        assert client.get(path + "/comments", headers=parent).status_code == 404
    own = post(client, parent)
    assert client.put(f"{BASE}/posts/{own['id']}/like", headers=teacher).status_code == 403
    assert client.get(f"{BASE}/posts/{own['id']}/comments", headers=director).status_code == 403
    if feed_backend == "mock":
        store.state().organizations[seed.ORG]["region"] = seed.NEIGHBORHOOD_REGION
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE organizations SET region=:r WHERE id=:org"),
                               {"r": seed.NEIGHBORHOOD_REGION, "org": seed.ORG})
    assert client.put(path + "/like", headers=parent).status_code == 200
    unlink(feed_backend, seed.CHILD, seed.PARENT)
    assert client.put(path + "/like", headers=parent).status_code == 404
    assert client.put(f"{BASE}/posts/{own['id']}/like", headers=parent).status_code == 403


def test_feed_concurrent_reactions_count_each_person_and_comment_once(client, parent, parent_other, feed_backend):
    own = post(client, parent, root=ORG)
    user = backend.users.get_user(seed.PARENT_OTHER)
    from app.core.auth import CurrentUser
    actor = CurrentUser(id=user.id, org_id=user.org_id, role=user.role)
    def react(_):
        backend.feed.like(actor, UUID(own["id"]), True)
        return backend.feed.comment(actor, UUID(own["id"]), "[TEST] 동시 댓글")
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(react, range(4)))
    result = client.get(f"{BASE}/posts/{own['id']}", headers=parent_other).json()["post"]
    assert (result["like_count"], result["comment_count"], result["liked_by_me"]) == (1, 4, True)
    assert len({r["id"] for r in rows}) == 4
    actions = [e["action"] for e in audit(feed_backend) if e["detail"].get("post_id") == own["id"]]
    assert actions.count("feed_liked") == 1 and actions.count("feed_comment_created") == 4


@pytest.fixture
def meetup_backend(feed_backend, monkeypatch):
    if feed_backend == "mock":
        from app.mock import meetups, calendar, notifications
    else:
        from app.modules.meetups import meetups
        from app.modules.documents import calendar
        from app.modules.notifications import notifications
    for name, module in (("meetups", meetups), ("calendar", calendar), ("notifications", notifications)):
        monkeypatch.setattr(backend, name, module)
    return feed_backend


def meetup_day(offset=0):
    """모임 시험이 쓰는 날짜예요. 후보는 지금보다 뒤 시각만 나와서, 날짜를 박아 두면 그날이 지난 뒤 시험이 깨져요.
    그래서 늘 한 주 넘게 남은 화요일을 0번째 날로 잡아요. 0~13번째 날이 기본 범위이고, 18·19번째 날은 그 밖의 토·일이에요."""
    from datetime import datetime, timedelta
    from app.core.schedule import KST
    today = datetime.now(KST).date()
    return (today + timedelta(days=(1 - today.weekday()) % 7 + 7 + offset)).isoformat()


def meetup(client, parent, **changes):
    data = {"title": "[TEST] 반 모임", "place": "[TEST] 가상 공원", "date_from": meetup_day(),
            "date_to": meetup_day(13), "duration_minutes": 60, "preference": "weekday_evening"} | changes
    return client.post(CLASS + "/meetups", headers=parent, json=data)


def meetup_url(row, action):
    return f"{BASE}/class-meetups/{row['id']}/{action}"


def test_meetup_candidates_avoid_calendar_and_dismissal_and_validate(client, parent, teacher, meetup_backend):
    from datetime import datetime, timedelta
    from tests.integration.api.test_calendar import add, confirm
    doc = add(meetup_backend, f"- 원 행사: {meetup_day()} ~ {meetup_day(1)}", targets=[seed.CLASS_STAR])
    confirm(client, teacher, doc, title="원 행사", day=meetup_day(), end_date=meetup_day(1))  # 학부모 쪽은 선생님이 확인한 원 일정만 피해요
    response = meetup(client, parent)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["attendance_count"] == 0 and row["attendees"] == [] and len(row["slots"]) == 3
    assert len({slot["start_at"][:10] for slot in row["slots"]}) == 3  # 하루에 몰지 않고 날마다 하나씩 골라요
    for slot in row["slots"]:
        start, end = (datetime.fromisoformat(slot[k]) for k in ("start_at", "end_at"))
        assert start.date().isoformat() >= meetup_day(2) and start.weekday() < 5
        assert end - start == timedelta(minutes=60)
        for t in seed.DISMISSAL_TIMES:
            dismissal = start.replace(hour=t.hour, minute=t.minute)
            assert end <= dismissal-timedelta(minutes=30) or start >= dismissal+timedelta(minutes=30)
    if meetup_backend == "db":
        with transaction() as connection:
            assert tuple(connection.scalar(text("SELECT dismissal_times FROM classrooms WHERE id=:id"),
                                           {"id": seed.CLASS_STAR})) == seed.DISMISSAL_TIMES
    for changes in ({"date_to": meetup_day(14)}, {"date_to": meetup_day(-1)}, {"title": " "},
                    {"duration_minutes": 29}, {"duration_minutes": 181}, {"preference": "unknown"}):
        err(meetup(client, parent, **changes), 422, "VALIDATION_FAILED")


def test_meetup_empty_candidates_and_weekend_window(client, parent, teacher, meetup_backend):
    from tests.integration.api.test_calendar import add, confirm
    err(meetup(client, parent, date_from=meetup_day(), date_to=meetup_day(), preference="weekend_day"), 422, "VALIDATION_FAILED")
    doc = add(meetup_backend, f"- 원 행사: {meetup_day()} ~ {meetup_day(13)}")
    confirm(client, teacher, doc, title="원 행사", day=meetup_day(), end_date=meetup_day(13))
    err(meetup(client, parent), 422, "VALIDATION_FAILED")
    confirm(client, teacher, doc, title="원 행사", day=meetup_day(), end_date=meetup_day(13), kind="period")
    row = meetup(client, parent).json()
    assert len(row["slots"]) == 3  # 신청 기간처럼 걸쳐 있는 일은 하루도 막지 않아요
    err(client.post(meetup_url(row, "fix"), headers=parent, json={"slot_id": str(uuid4())}), 422, "VALIDATION_FAILED")
    weekend = meetup(client, parent, date_from=meetup_day(18), date_to=meetup_day(19),
                     preference="weekend_day", duration_minutes=180).json()
    assert len(weekend["slots"]) == 3 and weekend["slots"][0]["start_at"] == f"{meetup_day(18)}T10:00:00+09:00"


def test_meetup_only_yes_names_and_no_or_unanswered_counts_are_private(client, parent, parent_other, meetup_backend):
    row = meetup(client, parent).json()
    url = meetup_url(row, "rsvp")
    for answer in ("no", "yes", "yes", "no"):
        result = client.put(url, headers=parent_other, json={"attendance": answer})
        assert result.status_code == 200, result.text
        result = result.json()
        assert result["attendees"] == (["바다 보호자(노을)"] if answer == "yes" else [])
        assert result["attendance_count"] == int(answer == "yes")
        own = client.get(CLASS + "/meetups", headers=parent_other).json()["items"][0]
        assert own["my_attendance"] == answer
        assert client.get(CLASS + "/meetups", headers=parent).json()["items"][0]["my_attendance"] is None
        assert not any(key in result for key in ("rsvps", "no_count", "unanswered_count"))
    assert client.get(CLASS + "/meetups", headers=parent_other).json()["items"][0] == result
    if meetup_backend == "db":
        with transaction() as connection:
            assert connection.scalar(text("SELECT count(*) FROM class_meetup_rsvps WHERE meetup_id=:id AND updated_at IS NOT NULL"),
                                     {"id": UUID(row["id"])}) == 1


def test_past_meetup_refuses_rsvp_and_past_slot_cannot_be_fixed(client, parent, parent_other, meetup_backend, monkeypatch):
    # 화면을 오래 열어 둔 채 시간이 지나도 지난 모임에는 참석 응답이 들어가지 않고, 지난 후보로 시간을 정하지 못해요.
    from datetime import datetime, timedelta
    from app.core import meetups as rules
    row = meetup(client, parent).json()
    first, last = (datetime.fromisoformat(row["slots"][i]["start_at"]) for i in (0, -1))
    rsvp, fix = meetup_url(row, "rsvp"), meetup_url(row, "fix")
    monkeypatch.setattr(rules, "now", lambda: first + timedelta(minutes=1))  # 첫 후보만 지남
    err(client.post(fix, headers=parent, json={"slot_id": row["slots"][0]["id"]}), 409, "INVALID_TRANSITION")
    assert client.put(rsvp, headers=parent_other, json={"attendance": "yes"}).status_code == 200  # 남은 후보가 있어요
    monkeypatch.setattr(rules, "now", lambda: last + timedelta(minutes=1))  # 후보가 모두 지남
    late = client.put(rsvp, headers=parent_other, json={"attendance": "no"})
    err(late, 409, "INVALID_TRANSITION")
    assert "지난 모임" in late.json()["error"]["message"]
    err(client.post(fix, headers=parent, json={"slot_id": row["slots"][-1]["id"]}), 409, "INVALID_TRANSITION")
    monkeypatch.setattr(rules, "now", lambda: first - timedelta(minutes=1))
    fixed = client.post(fix, headers=parent, json={"slot_id": row["slots"][-1]["id"]})
    assert fixed.status_code == 200, fixed.text
    monkeypatch.setattr(rules, "now", lambda: last + timedelta(minutes=1))  # 정한 시간이 지남
    err(client.put(rsvp, headers=parent_other, json={"attendance": "no"}), 409, "INVALID_TRANSITION")
    assert client.get(CLASS + "/meetups", headers=parent).json()["items"][0]["attendance_count"] == 1


def test_meetup_class_permissions_all_endpoints_and_unknown_org(client, parent, parent_other, teacher, director, meetup_backend):
    row = meetup(client, parent).json()
    unlink(meetup_backend, seed.demo_id("503"), seed.PARENT_OTHER)
    for actor in (parent_other, teacher, director):
        err(client.get(CLASS + "/meetups", headers=actor), 403, "FORBIDDEN")
        err(meetup(client, actor), 403, "FORBIDDEN")
        err(client.put(meetup_url(row, "rsvp"), headers=actor, json={"attendance": "yes"}), 403, "FORBIDDEN")
        err(client.post(meetup_url(row, "fix"), headers=actor, json={"slot_id": row["slots"][0]["id"]}), 403, "FORBIDDEN")
        err(client.post(meetup_url(row, "cancel"), headers=actor), 403, "FORBIDDEN")
    err(client.get(CLASS + "/meetups"), 401, "UNAUTHENTICATED")
    err(client.post(f"{BASE}/class-meetups/{uuid4()}/cancel", headers=parent), 404, "NOT_FOUND")
    err(client.get(f"{BASE}/classrooms/{seed.CLASS_SUN}/meetups", headers=parent), 403, "FORBIDDEN")


def test_meetup_organizer_fix_cancel_and_notifications_once(client, parent, parent_other, meetup_backend):
    row = meetup(client, parent).json()
    choice = {"slot_id": row["slots"][0]["id"]}
    err(client.post(meetup_url(row, "fix"), headers=parent_other, json=choice), 403, "FORBIDDEN")
    err(client.post(meetup_url(row, "cancel"), headers=parent_other), 403, "FORBIDDEN")
    err(client.post(meetup_url(row, "fix"), headers=parent, json={"slot_id": str(uuid4())}), 422, "VALIDATION_FAILED")
    for _ in range(2):
        fixed = client.post(meetup_url(row, "fix"), headers=parent, json=choice)
        assert fixed.status_code == 200 and fixed.json()["status"] == "fixed"
        assert fixed.json()["fixed_slot_id"] == choice["slot_id"]
    err(client.post(meetup_url(row, "fix"), headers=parent, json={"slot_id": row["slots"][1]["id"]}), 409, "INVALID_TRANSITION")
    for _ in range(2):
        cancelled = client.post(meetup_url(row, "cancel"), headers=parent)
        assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    err(client.put(meetup_url(row, "rsvp"), headers=parent, json={"attendance": "yes"}), 409, "INVALID_TRANSITION")
    err(client.post(meetup_url(row, "fix"), headers=parent, json=choice), 409, "INVALID_TRANSITION")
    if meetup_backend == "mock":
        notes = [n.__dict__ for n in store.state().notifications.values() if n.kind.startswith("class_meetup_")]
    else:
        with transaction() as connection:
            notes = connection.execute(text("SELECT * FROM notifications WHERE kind LIKE 'class_meetup_%'")).mappings().all()
    recipients = {uid for c in seed.CHILDREN if c["classroom_id"] == seed.CLASS_STAR for uid in c["guardian_ids"]}
    assert len(notes) == 2 * len(recipients) and {n["recipient_id"] for n in notes} == recipients
    assert len({n["dedupe_key"] for n in notes}) == len(notes)
    for actor in (parent, parent_other):
        assert client.get(BASE + "/notifications", headers=actor).status_code == 200


@pytest.fixture
def missed_backend(meetup_backend, monkeypatch):
    if meetup_backend == "mock":
        from app.mock import missed
    else:
        from app.modules.feed import missed
    monkeypatch.setattr(backend, "missed", missed)
    calls = []

    class SummaryModel:
        result = {"summary": ["[TEST] 하늘이 준비물을 나눠요.", "[TEST] 모임 시간을 정해요.", "[TEST] 원문을 확인해요."]}

        def __init__(self, role, **options):
            assert role == "DOCUMENT" and options == {"retry_delays": ()}

        def json(self, system, payload):
            calls.append((system, json.loads(payload)))
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

    monkeypatch.setattr("agents.ask.OpenAIModel", SummaryModel)
    return meetup_backend, calls, SummaryModel


def missed_post(mode, body="[TEST] 하늘이 준비물", **changes):
    row = {"id": uuid4(), "org_id": seed.ORG, "lane": "class", "classroom_id": seed.CLASS_STAR,
           "author_id": seed.PARENT, "body": body, "status": "published", "created_at": store.now(),
           "deleted_at": None} | changes
    if mode == "mock":
        store.state().feed_posts[row["id"]] = row
    else:
        with transaction() as connection:
            connection.execute(text("INSERT INTO feed_posts (" + ",".join(row) + ") VALUES (" +
                                    ",".join(":" + k for k in row) + ")"), row)
    return row


def test_missed_empty_range_masking_cache_and_separate_guardian_read(client, parent, parent_other, missed_backend):
    from datetime import datetime
    mode, calls, _ = missed_backend
    url = CLASS + "/missed"
    old = meetup(client, parent).json()
    marker = client.post(url + "/read", headers=parent).json()["read_at"]
    client.post(url + "/read", headers=parent_other)
    empty = client.get(url, headers=parent).json()
    assert empty == {"read_at": marker, "post_count": 0, "summary": [], "status": "empty", "conflicts": []}
    assert calls == []
    missed_post(mode, created_at=datetime.fromisoformat(marker))  # 마지막으로 본 순간은 포함하지 않아요.
    missed_post(mode, lane="org", classroom_id=None)
    missed_post(mode, classroom_id=seed.CLASS_SUN)
    missed_post(mode, deleted_at=store.now())
    missed_post(mode, body="[TEST] 하늘이 010-1234-5678 test@example.com 900101-1234567 123-45-67890")
    result = client.get(url, headers=parent).json()
    assert result["post_count"] == 1 and result["status"] == "ok" and len(result["summary"]) == 3
    assert len(calls) == 1 and "아이 이름은 그대로" in calls[0][0] and "다른 집 사정" in calls[0][0]
    payload = calls[0][1]["posts"]
    sent = payload[0]["body"]
    if mode == "db":  # 실제 원 명부의 이름은 자리표로 바꿔 보내요.
        assert "하늘" not in sent
        sent = re.sub(r"⟪아이\d+⟫", "하늘", sent)
    assert len(payload) == 1 and sent == "[TEST] 하늘이 [전화번호] [이메일] [주민등록번호] [계좌번호]"
    assert client.get(url, headers=parent).json() == result and len(calls) == 1
    missed_post(mode)
    assert client.get(url, headers=parent).json()["post_count"] == 2 and len(calls) == 2
    assert client.get(url, headers=parent_other).json()["post_count"] == 2 and len(calls) == 3
    assert client.post(url + "/read", headers=parent).status_code == 200
    assert client.get(url, headers=parent).json()["status"] == "empty" and len(calls) == 3
    assert client.get(url, headers=parent_other).json()["post_count"] == 2 and len(calls) == 3
    assert old["id"] not in {c["meetup_id"] for c in result["conflicts"]}


def test_missed_latest_fifty_and_deleted_post_invalidates_same_last_id(client, parent, missed_backend):
    mode, calls, _ = missed_backend
    url = CLASS + "/missed"
    client.post(url + "/read", headers=parent)
    # 빠른 시계에서 같은 시각이 나오면 UUID 정렬이 섞여요. 이 시험의 '최신' 순서를 명시해요.
    start = store.now()
    rows = [missed_post(mode, body=f"[TEST] 글 {i}", created_at=start + timedelta(microseconds=i)) for i in range(53)]
    first = client.get(url, headers=parent).json()
    assert first["post_count"] == 50 and len(calls) == 1
    assert [p["id"] for p in calls[0][1]["posts"]] == [str(p["id"]) for p in rows[-50:]]
    removed = rows[-2]["id"]
    if mode == "mock":
        store.state().feed_posts[removed]["deleted_at"] = store.now()
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE feed_posts SET deleted_at=clock_timestamp() WHERE id=:id"), {"id": removed})
    assert client.get(url, headers=parent).json()["post_count"] == 50 and len(calls) == 2
    assert calls[-1][1]["posts"][-1]["id"] == str(rows[-1]["id"])
    assert str(removed) not in {p["id"] for p in calls[-1][1]["posts"]}


@pytest.mark.parametrize("size", [1, 2, 3, 4])
def test_missed_summary_preserves_all_lines(client, parent, missed_backend, size):
    mode, calls, model = missed_backend
    for i in range(size):
        missed_post(mode, f"[TEST] 소식 {i}")
    model.result = {"summary": [f"[TEST] 요약 {i}" for i in range(size)]}
    for _ in range(2):
        data = client.get(CLASS + "/missed", headers=parent).json()
        assert data["status"] == "ok" and data["summary"] == model.result["summary"]
    assert len(calls) == 1


def test_missed_summary_failure_and_calendar_conflicts_include_open_candidates(client, parent, teacher, missed_backend):
    from tests.integration.api.test_calendar import add, confirm
    mode, calls, model = missed_backend
    url = CLASS + "/missed"
    old = meetup(client, parent).json()
    client.post(url + "/read", headers=parent)
    opened, fixed, cancelled = [meetup(client, parent).json() for _ in range(3)]
    client.post(meetup_url(fixed, "fix"), headers=parent, json={"slot_id": fixed["slots"][0]["id"]})
    client.post(meetup_url(cancelled, "cancel"), headers=parent)
    days = [slot["start_at"][:10] for slot in opened["slots"]]
    doc = add(mode, f"- 원 행사 변경: {min(days)} ~ {max(days)}", targets=[seed.CLASS_STAR])
    confirm(client, teacher, doc, title="원 행사 변경", day=min(days), end_date=max(days))
    result = client.get(url, headers=parent).json()
    assert result["status"] == "empty" and calls == []
    conflicts = result["conflicts"]
    assert len(conflicts) == 4 and {c["meetup_id"] for c in conflicts} == {opened["id"], fixed["id"]}
    assert old["id"] not in {c["meetup_id"] for c in conflicts}
    assert {c["slot_id"] for c in conflicts if c["meetup_id"] == fixed["id"]} == {fixed["slots"][0]["id"]}
    assert all(c["events"][0]["title"] == "원 행사 변경" for c in conflicts)
    missed_post(mode)
    for bad in (RuntimeError("[TEST] 호출 실패"), {"summary": []}, {"summary": ["줄\n바꿈", "둘", "셋"]}):
        model.result = bad
        result = client.get(url, headers=parent).json()
        assert result["status"] == "summary_failed" and result["summary"] == [] and result["post_count"] == 1
        assert result["conflicts"] == conflicts
    assert len(calls) == 3  # 실패는 캐시하지 않아 같은 글도 다시 요약할 수 있어요.
    model.result = {"summary": ["[TEST] 하나", "[TEST] 둘", "[TEST] 셋"]}
    assert client.get(url, headers=parent).json()["status"] == "ok" and len(calls) == 4
    assert client.get(url, headers=parent).json()["status"] == "ok" and len(calls) == 4


def test_missed_permissions_apply_before_model_and_after_guardian_unlink(client, parent, parent_other, teacher, director, missed_backend):
    mode, calls, _ = missed_backend
    url = CLASS + "/missed"
    unlink(mode, seed.demo_id("503"), seed.PARENT_OTHER)
    for actor in (teacher, director, parent_other):
        err(client.get(url, headers=actor), 403, "FORBIDDEN")
        err(client.post(url + "/read", headers=actor), 403, "FORBIDDEN")
    err(client.get(url), 401, "UNAUTHENTICATED")
    err(client.post(url + "/read"), 401, "UNAUTHENTICATED")
    err(client.get(f"{BASE}/classrooms/{seed.CLASS_SUN}/missed", headers=parent), 403, "FORBIDDEN")
    err(client.get(f"{BASE}/classrooms/{uuid4()}/missed", headers=parent), 404, "NOT_FOUND")
    assert calls == []
    assert client.get(url, headers=parent).status_code == 200 and len(calls) == 1
    unlink(mode, seed.CHILD, seed.PARENT)
    err(client.get(url, headers=parent), 403, "FORBIDDEN")
    err(client.post(url + "/read", headers=parent), 403, "FORBIDDEN")
    assert len(calls) == 1


@pytest.fixture
def bus_backend(feed_backend, monkeypatch):
    from app.core import bus as rules
    if feed_backend == "mock":
        from app.mock import bus, notifications
    else:
        from app.modules.bus import bus
        from app.modules.notifications import notifications
    monkeypatch.setattr(backend, "bus", bus)
    monkeypatch.setattr(backend, "notifications", notifications)
    clock = [store.now()]
    monkeypatch.setattr(rules, "now", lambda: clock[0])
    return feed_backend, clock


def bus_start(client, teacher, direction="inbound"):
    response = client.post(f"{BASE}/bus/routes/{seed.BUS_ROUTE}/runs", headers=teacher, json={"direction": direction})
    assert response.status_code == 201, response.text
    return response.json()


def bus_position(client, teacher, run, index):
    point = {k: seed.BUS_STOPS[index][k] for k in ("latitude", "longitude")}
    return client.post(f"{BASE}/bus/runs/{run['id']}/positions", headers=teacher, json=point)


def bus_data(mode, table, run_id):
    if mode == "mock":
        state = store.state()
        if table == "bus_positions":
            return state.bus_positions.get(UUID(run_id), [])
        return [n.__dict__ for n in state.notifications.values() if n.kind == "bus_arriving"]
    with transaction() as c:
        sql = "SELECT * FROM bus_positions WHERE run_id=:id" if table == "bus_positions" else "SELECT * FROM notifications WHERE kind='bus_arriving'"
        return [dict(r) for r in c.execute(text(sql), {"id": UUID(run_id)}).mappings()]


def bus_ended(mode, run_id, reason):
    if mode == "mock":
        run = store.state().bus_runs[UUID(run_id)]
    else:
        with transaction() as c:
            run = c.execute(text("SELECT * FROM bus_runs WHERE id=:id"), {"id": UUID(run_id)}).mappings().one()
    assert run["status"] == "ended" and run["ended_at"] is not None
    assert not bus_data(mode, "bus_positions", run_id)
    assert [e["detail"] for e in audit(mode) if e["action"] == "completed" and
            e["detail"].get("run_id") == run_id] == [{"run_id": run_id, "reason": reason}]


@pytest.mark.parametrize("direction", ["inbound", "outbound"])
def test_bus_last_stop_ends_and_erases_positions_in_both_directions(client, parent, teacher, bus_backend, direction):
    run = bus_start(client, teacher, direction)
    indices = list(range(len(seed.BUS_STOPS)))
    if direction == "outbound":
        indices.reverse()
    for i, index in enumerate(indices):
        response = bus_position(client, teacher, run, index)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == ("ended" if i == len(indices) - 1 else "running")
    ended = response.json()
    assert set(ended) == set(run) and len(ended["stop_arrivals"]) == len(indices)
    assert client.get(f"{BASE}/children/{seed.CHILD}/bus", headers=parent).json()["running"] is False
    err(bus_position(client, teacher, run, indices[-1]), 409, "INVALID_TRANSITION")
    assert client.post(f"{BASE}/bus/runs/{run['id']}/end", headers=teacher).json() == ended
    bus_ended(bus_backend[0], run["id"], "last_stop")


def test_bus_running_run_is_the_same_for_every_teacher_and_both_children(client, teacher, teacher_other, parent_other, bus_backend):
    def route(actor):
        return next(r for r in client.get(BASE + "/bus/routes", headers=actor).json()["items"] if r["id"] == str(seed.BUS_ROUTE))
    assert route(teacher)["running"] is None
    run = bus_start(client, teacher)
    assert route(teacher)["running"] == run | {"mine": True}
    assert route(teacher_other)["running"] == run | {"mine": False}
    err(bus_position(client, teacher_other, run, 0), 403, "FORBIDDEN")
    for child in (seed.CHILD_OTHER, seed.demo_id("503")):
        assert client.get(f"{BASE}/children/{child}/bus", headers=parent_other).json()["running"] is True
    client.post(f"{BASE}/bus/runs/{run['id']}/end", headers=teacher)
    assert route(teacher_other)["running"] is None


@pytest.mark.parametrize("has_position", [False, True])
def test_bus_parent_read_ends_at_ten_minutes_since_latest_position_or_start(client, parent, teacher, bus_backend, has_position):
    from datetime import timedelta
    mode, clock = bus_backend
    run = bus_start(client, teacher)
    if has_position:
        clock[0] += timedelta(minutes=9)
        assert bus_position(client, teacher, run, 0).status_code == 200
    clock[0] += timedelta(minutes=10, microseconds=-1)
    url = f"{BASE}/children/{seed.CHILD}/bus"
    assert client.get(url, headers=parent).json()["running"]
    clock[0] += timedelta(microseconds=1)
    assert client.get(url, headers=parent).json()["running"] is False
    assert client.get(url, headers=parent).json()["running"] is False
    bus_ended(mode, run["id"], "idle")


@pytest.mark.parametrize("surface", ["routes", "start", "position"])
def test_bus_idle_cleanup_before_listing_start_and_late_position_persists(client, teacher, bus_backend, surface):
    from datetime import timedelta
    mode, clock = bus_backend
    run = bus_start(client, teacher)
    assert bus_position(client, teacher, run, 0).status_code == 200
    clock[0] += timedelta(minutes=11)
    if surface == "routes":
        assert client.get(BASE + "/bus/routes", headers=teacher).status_code == 200
    elif surface == "start":
        assert bus_start(client, teacher)["id"] != run["id"]
    else:
        err(bus_position(client, teacher, run, 1), 409, "INVALID_TRANSITION")
    bus_ended(mode, run["id"], "idle")


def test_bus_running_only_child_view_and_numeric_eta_speed_fallback(client, parent, teacher, bus_backend):
    from datetime import timedelta
    from app.core import bus as rules
    url = f"{BASE}/children/{seed.CHILD}/bus"
    assert client.get(url, headers=parent).json()["running"] is False
    run = bus_start(client, teacher)
    empty = client.get(url, headers=parent).json()
    assert empty["running"] and empty["status"] == "awaiting_position" and empty["estimated_arrival_at"] is None
    assert bus_position(client, teacher, run, 0).status_code == 200
    result = client.get(url, headers=parent).json()
    assert set(result) == {"running", "remaining_stop_count", "estimated_arrival_at", "last_position_at", "status",
                           "direction", "stops", "progress"}
    mine = [s for s in result["stops"] if s["mine"]]
    assert [s["name"] for s in result["stops"]] == [s["name"] for s in seed.BUS_STOPS] and len(mine) == 1
    assert mine[0]["estimated_arrival_at"] == result["estimated_arrival_at"] and result["progress"] == 0
    assert result["remaining_stop_count"] == 3 and result["status"] == "running"
    assert "latitude" not in json.dumps(result) and "longitude" not in json.dumps(result)
    t = bus_backend[1][0]
    path = [{"id": uuid4(), "stop_order": i + 1, "name": "[TEST]", "latitude": 0., "longitude": lon}
            for i, lon in enumerate((0.01, 0.02))]
    fixed = {"status": "running", "direction": "inbound", "stop_arrivals": {}}
    sample = {"latitude": 0., "longitude": 0., "recorded_at": t}
    def seconds(samples):
        return (rules.view(fixed, path, samples, path[-1]["id"])["estimated_arrival_at"] - samples[-1]["recorded_at"]).total_seconds()
    assert rules.distance(sample, path[0]) == pytest.approx(1111.949266, abs=.001)
    assert seconds([sample]) == pytest.approx(504.779707, abs=.001)  # 2223.8985m / 5m/s + 2회 정차
    moving = sample | {"longitude": .005, "recorded_at": t + timedelta(seconds=55.597463)}  # 10m/s
    assert seconds([sample, moving]) == pytest.approx(226.79239, abs=.001)
    stopped = sample | {"recorded_at": t + timedelta(seconds=60)}
    assert seconds([sample, stopped]) == pytest.approx(504.779707, abs=.001)
    fixed["stop_arrivals"][str(path[0]["id"])] = t.isoformat()
    assert rules.due(fixed, path, [sample], path[0]["id"])  # 첫 수신이 도착 순간이어도 한 번 알려요.


def close_org(mode, start, end):
    # 선생님이 원 일정에서 확인한 쉬는 날이에요(POST /calendar/events closed=true가 남기는 행).
    doc = store.Document(id=uuid4(), org_id=seed.ORG, title="[TEST] 겨울방학 안내", doc_type="notice", visibility="all",
                         content_sha256=str(uuid4()), effective_from=start, created_at=store.now())
    event = {"id": uuid4(), "org_id": seed.ORG, "document_id": doc.id, "title": "겨울방학", "date": start,
             "end_date": end, "closed": True, "confirmed_by": seed.TEACHER, "status": "confirmed", "evidence": {}}
    if mode == "mock":
        store.state().documents[doc.id] = doc
        store.state().org_events[event["id"]] = event
        return
    values = asdict(doc)
    with transaction() as c:
        c.execute(text("INSERT INTO documents (" + ",".join(values) + ") VALUES (" + ",".join(":" + k for k in values) + ")"),
                  values)
        c.execute(text("INSERT INTO org_events(id,org_id,document_id,title,date,end_date,closed,confirmed_by) "
                       "VALUES (:id,:org_id,:document_id,:title,:date,:end_date,:closed,:confirmed_by)"), event)


def test_bus_waiting_view_names_the_stops_of_the_next_scheduled_run(client, parent, parent_other, teacher, bus_backend, monkeypatch):
    from dataclasses import replace
    from datetime import datetime
    from app.core import bus as rules
    mode, clock = bus_backend
    url = f"{BASE}/children/{seed.CHILD}/bus"
    names = [s["name"] for s in seed.BUS_STOPS]  # 우리 정류장은 넷째
    inbound = {"running": False, "stops": [{"name": n, "mine": i == 3} for i, n in enumerate(names)]}
    outbound = {"running": False, "stops": inbound["stops"][::-1]}

    def view(day, hour, minute):  # 2026-12-23은 수요일. 시간표는 평일 등원 08:20·하원 16:50
        clock[0] = datetime(2026, 12, day, hour, minute, tzinfo=rules.KST)
        return client.get(url, headers=parent).json()

    assert view(23, 7, 0) == view(23, 8, 29) == inbound  # 08:30 전까지는 등원이 아직 뜰 수 있어요
    assert view(23, 8, 30) == view(23, 16, 59) == outbound
    assert view(23, 17, 0) == view(26, 12, 0) == inbound  # 오늘 것이 끝났거나 토요일이면 다음 등원
    with monkeypatch.context() as m:
        m.setattr(rules, "settings", replace(rules.settings, holidays=(datetime(2026, 12, 23).date(),)))
        assert view(23, 12, 0) == inbound  # 휴원일에는 오늘 하원이 없어요
    close_org(mode, datetime(2026, 12, 22).date(), datetime(2026, 12, 23).date())
    assert view(23, 12, 0) == inbound  # 선생님이 확인한 방학 날에도 오늘 하원이 없어요
    assert view(22, 8, 30) == inbound  # 방학 첫날 등원 시각이 지나도 하원이 아니라 방학 뒤 첫 등원(12/24)을 기다려요
    err(client.get(url, headers=parent_other), 403, "FORBIDDEN")
    err(client.get(url, headers=teacher), 403, "FORBIDDEN")
    stranger = uuid4()
    if mode == "mock":
        state = store.state()
        state.children[seed.CHILD_OTHER].org_id = uuid4()
        stranger = seed.CHILD_OTHER
        state.bus_stop_children.clear()
    else:
        with transaction() as c:
            org = c.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 다른 원') RETURNING id"))
            room = c.scalar(text("INSERT INTO classrooms(org_id,name,school_year) VALUES (:org,'[TEST] 반',2026) RETURNING id"), {"org": org})
            c.execute(text("INSERT INTO children(id,org_id,classroom_id,display_name) VALUES (:id,:org,:room,'[TEST]')"),
                      {"id": stranger, "org": org, "room": room})
            c.execute(text("DELETE FROM bus_stop_children"))
    err(client.get(f"{BASE}/children/{stranger}/bus", headers=parent), 404, "NOT_FOUND")
    assert view(23, 7, 0) == {"running": False, "stops": []}  # 타는 노선이 없는 아이


def test_bus_five_minute_notice_once_per_child_and_all_current_guardians(client, parent, parent_other, teacher, bus_backend):
    from datetime import timedelta
    mode, clock = bus_backend
    extra = seed.PARENT_OTHER
    if mode == "mock":
        store.state().children[seed.CHILD].guardian_ids.append(extra)
    else:
        with transaction() as c:
            c.execute(text("INSERT INTO child_guardians(child_id,org_id,user_id,relation) VALUES (:child,:org,:uid,'other')"),
                      {"child": seed.CHILD, "org": seed.ORG, "uid": extra})
    run = bus_start(client, teacher)
    # 첫 위치는 충분히 멀어 아직 알림이 없어요.
    far = {"latitude": 37.45, "longitude": 127.0}
    assert client.post(f"{BASE}/bus/runs/{run['id']}/positions", headers=teacher, json=far).status_code == 200
    assert bus_data(mode, "notifications", run["id"]) == []
    clock[0] += timedelta(seconds=1)
    assert bus_position(client, teacher, run, 0).status_code == 200
    clock[0] += timedelta(seconds=1)
    assert bus_position(client, teacher, run, 1).status_code == 200
    before = bus_data(mode, "notifications", run["id"])
    assert {n["recipient_id"] for n in before} == {seed.PARENT, extra}
    for _ in range(2):
        assert bus_position(client, teacher, run, 1).status_code == 200
    assert bus_data(mode, "notifications", run["id"]) == before
    assert len({n["dedupe_key"] for n in before}) == len(before)
    assert all(n["deliver_after"] == n["created_at"] for n in before)
    for actor in (parent, parent_other):
        assert client.get(BASE + "/notifications", headers=actor).status_code == 200


def test_bus_scope_operator_validation_and_one_running_route(client, parent, parent_other, teacher, teacher_other, director, bus_backend):
    from dataclasses import replace
    run = bus_start(client, teacher)
    root = f"{BASE}/bus/runs/{run['id']}"
    child_url = f"{BASE}/children/{seed.CHILD}/bus"
    unassigned = seed.demo_id("503")
    if bus_backend[0] == "mock":
        for d in ("inbound", "outbound"):
            store.state().bus_stop_children.pop((unassigned, d))
    else:
        with transaction() as c:
            c.execute(text("DELETE FROM bus_stop_children WHERE child_id=:id"), {"id": unassigned})
    assert client.get(f"{BASE}/children/{unassigned}/bus", headers=parent_other).json()["running"] is False
    for actor in (parent_other, teacher, director):
        err(client.get(child_url, headers=actor), 403, "FORBIDDEN")
    for actor in (parent, parent_other):
        err(client.get(BASE + "/bus/routes", headers=actor), 403, "FORBIDDEN")
        err(client.post(f"{BASE}/bus/routes/{seed.BUS_ROUTE}/runs", headers=actor, json={"direction": "inbound"}), 403, "FORBIDDEN")
    for actor in (parent, teacher_other, director):
        err(client.post(root + "/positions", headers=actor, json={"latitude": 0, "longitude": 0}), 403, "FORBIDDEN")
        err(client.post(root + "/end", headers=actor), 403, "FORBIDDEN")
    err(client.get(child_url), 401, "UNAUTHENTICATED")
    err(client.get(f"{BASE}/children/{uuid4()}/bus", headers=parent), 404, "NOT_FOUND")
    err(client.post(f"{BASE}/bus/runs/{uuid4()}/end", headers=teacher), 404, "NOT_FOUND")
    err(client.post(f"{BASE}/bus/routes/{seed.BUS_ROUTE}/runs", headers=teacher, json={"direction": "outbound"}), 409, "INVALID_TRANSITION")
    for body in ({"latitude": 91, "longitude": 0}, {"latitude": 0, "longitude": -181},
                 {"latitude": 0, "longitude": 0, "recorded_at": "2099-01-01T00:00:00Z"}):
        err(client.post(root + "/positions", headers=teacher, json=body), 422, "VALIDATION_FAILED")
    actor = store.state().users[seed.PARENT]
    foreign = replace(actor, org_id=uuid4())
    headers = {"Authorization": "Bearer " + issue_token(foreign)}
    # 검증된 사용자만 외부 기관 역할을 재현해요. 다른 기관 자료가 있는지도 숨겨요.
    original = backend.users.get_user
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(backend.users, "get_user", lambda uid: foreign if uid == foreign.id else original(uid))
        err(client.get(child_url, headers=headers), 404, "NOT_FOUND")
    unlink(bus_backend[0], seed.CHILD, seed.PARENT)
    err(client.get(child_url, headers=parent), 403, "FORBIDDEN")


def test_bus_stale_boundary_arrival_and_stop_order_do_not_regress(client, parent, teacher, bus_backend):
    from datetime import timedelta
    run = bus_start(client, teacher)
    url = f"{BASE}/children/{seed.CHILD}/bus"
    clock = bus_backend[1]
    assert bus_position(client, teacher, run, 0).status_code == 200
    clock[0] += timedelta(minutes=3)
    assert client.get(url, headers=parent).json()["status"] == "running"
    clock[0] += timedelta(microseconds=1)
    assert client.get(url, headers=parent).json()["status"] == "stale"
    for index in (1, 2, 3, 0):
        clock[0] += timedelta(minutes=1)
        assert bus_position(client, teacher, run, index).status_code == 200
    got = client.get(url, headers=parent).json()
    assert got["remaining_stop_count"] == 0 and got["status"] == "arrived" and got["estimated_arrival_at"]
    assert got["progress"] == 3  # 첫 정류장으로 돌아간 위치를 받아도 줄 위 자리는 뒤로 가지 않아요
    assert len(bus_position(client, teacher, run, 0).json()["stop_arrivals"]) == 4


def test_bus_end_erases_positions_atomically_keeps_summary_and_allows_next_run(client, parent, teacher, bus_backend, monkeypatch):
    from datetime import datetime
    from app.core import bus as rules
    mode, _ = bus_backend
    run = bus_start(client, teacher)
    assert bus_position(client, teacher, run, 0).status_code == 200
    root = f"{BASE}/bus/runs/{run['id']}"
    if mode == "db":
        # 종료 UPDATE 뒤 DELETE가 실패하면 종료와 삭제 모두 롤백돼야 해요.
        with transaction() as c:
            c.execute(text("CREATE FUNCTION test_bus_no_delete() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION '[TEST] 지우기 실패'; END $$"))
            c.execute(text("CREATE TRIGGER test_bus_no_delete BEFORE DELETE ON bus_positions FOR EACH ROW EXECUTE FUNCTION test_bus_no_delete()"))
        try:
            failed = client.post(root + "/end", headers=teacher)
            err(failed, 500, "INTERNAL_ERROR")
            assert "지우기 실패" not in failed.text
            assert bus_data(mode, "bus_positions", run["id"])
            assert client.get(f"{BASE}/children/{seed.CHILD}/bus", headers=parent).json()["running"]
        finally:
            with transaction() as c:
                c.execute(text("DROP TRIGGER test_bus_no_delete ON bus_positions; DROP FUNCTION test_bus_no_delete()"))
    ended = client.post(root + "/end", headers=teacher)
    assert ended.status_code == 200, ended.text
    summary = ended.json()
    assert summary["status"] == "ended" and summary["ended_at"] and len(summary["stop_arrivals"]) == 1
    assert "latitude" not in json.dumps(summary) and "longitude" not in json.dumps(summary)
    assert not bus_data(mode, "bus_positions", run["id"])
    assert client.get(f"{BASE}/children/{seed.CHILD}/bus", headers=parent).json()["running"] is False
    repeated = client.post(root + "/end", headers=teacher).json()
    assert datetime.fromisoformat(repeated.pop("ended_at")) == datetime.fromisoformat(summary["ended_at"])
    assert repeated == {k: v for k, v in summary.items() if k != "ended_at"}
    err(bus_position(client, teacher, run, 1), 409, "INVALID_TRANSITION")
    bus_ended(mode, run["id"], "manual")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rules, "now", lambda: bus_backend[1][0])
        assert bus_start(client, teacher)["id"] != run["id"]


def test_bus_simulator_reverse_route_and_failure_cleanup(client, teacher, bus_backend, monkeypatch):
    from datetime import timedelta
    import httpx
    from tools.simulate_bus import simulate
    import tools.simulate_bus as simulator
    def tick(_):
        bus_backend[1][0] += timedelta(seconds=1)
    monkeypatch.setattr(simulator, "sleep", tick)
    class DemoClient:
        def get(self, url):
            return client.get(url, headers=teacher)
        def post(self, url, **kwargs):
            return client.post(url, headers=teacher, **kwargs)
    ended = simulate(DemoClient(), "outbound", 0)
    assert ended["status"] == "ended" and len(ended["stop_arrivals"]) == 6
    assert min(ended["stop_arrivals"], key=ended["stop_arrivals"].get) == str(seed.BUS_STOPS[-1]["id"])
    assert not bus_data(bus_backend[0], "bus_positions", ended["id"])
    count = [0]
    class BrokenClient(DemoClient):
        def post(self, url, **kwargs):
            if url.endswith("/positions"):
                count[0] += 1
                raise httpx.ConnectError("[TEST] 전송 실패")
            return super().post(url, **kwargs)
    with pytest.raises(httpx.ConnectError):
        simulate(BrokenClient(), "inbound", 0)
    assert count == [1]
    assert bus_start(client, teacher)["status"] == "running"


def test_class_post_author_shows_whose_guardian_within_the_class(client, parent, parent_other):
    mine, theirs = post(client, parent), post(client, parent_other)
    labels = lambda actor: {p["id"]: p["author_label"] for p in client.get(CLASS + "/posts", headers=actor).json()["items"]}
    assert labels(parent_other)[mine["id"]] == "하늘이 보호자"
    # 다른 반(햇님반)에도 아이가 있는 보호자는 이 반 아이 이름만 보여요. 반 모임 참석자 명단과 같은 범위예요.
    assert labels(parent)[theirs["id"]] == "노을이 보호자"
    assert client.get(f"{BASE}/posts/{mine['id']}", headers=parent_other).json()["post"]["author_label"] == "하늘이 보호자"
    assert post(client, parent, root=ORG)["author_label"] is None  # 원 소식은 전처럼 이름 없이


# 올리는 사람이 고른 원 소식만 같은 원의 보호자에게 한 번씩 알려요.
def org_notices(mode):
    if mode == "mock":
        return [n.__dict__ for n in store.state().notifications.values() if n.kind == "org_post"]
    with transaction() as c:
        return [dict(n) for n in c.execute(text("SELECT * FROM notifications WHERE kind='org_post'")).mappings()]


@pytest.mark.parametrize("value", [None, "false", "true"])
def test_org_notice_opt_in_and_first_line(client, teacher, feed_backend, value):
    fields = {} if value is None else {"notify": value}
    own = post(client, teacher, root=ORG, tags=[], body="[TEST] 원 소식 첫 줄\n둘째 줄", **fields)
    rows = org_notices(feed_backend)
    assert bool(rows) == (value == "true")
    assert all(n["title"] == "원 소식이 올라왔어요" and n["body"] == "[TEST] 원 소식 첫 줄"
               and str(n["subject_id"]) == own["id"] and n["subject_type"] == "feed_post" for n in rows)


def test_org_notice_recipients_are_deduped(client, teacher, feed_backend):
    own = post(client, teacher, root=ORG, tags=[], notify="true")
    rows = org_notices(feed_backend)
    # parent02는 두 반의 아이와 연결돼 있지만 한 줄만 받아요.
    assert sum(n["recipient_id"] == seed.PARENT for n in rows) == 1
    assert sum(n["recipient_id"] == seed.PARENT_OTHER for n in rows) == 1
    assert len(rows) == len({n["recipient_id"] for n in rows})
    user = backend.users.get_user(seed.TEACHER)
    if feed_backend == "mock":
        event = next(e for e in store.state().events if e.action == "feed_post_created" and e.detail["post_id"] == own["id"])
        feed.notify_org(user, store.state().feed_posts[UUID(own["id"])], event)
    else:
        from app.modules.feed import feed as db_feed
        with transaction() as c:
            event = c.execute(text("SELECT * FROM events WHERE action='feed_post_created' ORDER BY id DESC LIMIT 1")).mappings().one()
            db_feed.notify_org(c, user, {"id": UUID(own["id"]), "body": "[TEST]"}, event)
    assert org_notices(feed_backend) == rows


def test_org_notice_only_org_and_valid_boolean(client, parent, teacher, feed_backend):
    assert create(client, teacher, root=ORG, tags=[], notify="maybe").status_code == 422
    own = post(client, parent, tags=[], notify="true")
    assert own["lane"] == "class"
    # 보호자가 올린 원 소식으로는 다른 보호자에게 알림이 가지 않아요.
    assert post(client, parent, root=ORG, tags=[], notify="true")["lane"] == "org"
    assert not org_notices(feed_backend)


def test_org_notice_uses_delivery_schedule(client, teacher, feed_backend, monkeypatch):
    from datetime import datetime
    from app.core.schedule import KST
    from app.mock import notifications as mock_notifications
    from app.modules.notifications import notifications as db_notifications
    later = datetime(2099, 1, 5, 9, tzinfo=KST)
    monkeypatch.setattr(mock_notifications if feed_backend == "mock" else db_notifications,
                        "deliver_after", lambda *a, **kw: later)
    post(client, teacher, root=ORG, tags=[], notify="true")
    assert all(n["deliver_after"] == later for n in org_notices(feed_backend))


@pytest.mark.parametrize("action", ["delete", "hide"])
def test_org_notice_cancelled_before_delivery(client, teacher, director, feed_backend, action):
    own = post(client, teacher, root=ORG, tags=[], notify="true")
    assert org_notices(feed_backend)
    url = f"{BASE}/posts/{own['id']}"
    response = client.delete(url, headers=teacher) if action == "delete" else client.patch(url, headers=director, json={"status": "hidden"})
    assert response.status_code in (200, 204), response.text
    assert not org_notices(feed_backend)


def test_org_notice_push_keeps_lock_screen_private():
    from app.modules.notifications import push
    msg = push.message(123, "org_post", None, "[TEST] token")["message"]
    assert msg["notification"] == {"title": "원 소식이 올라왔어요", "body": push.PUSH_BODY}
    assert msg["android"]["priority"] == "normal"
