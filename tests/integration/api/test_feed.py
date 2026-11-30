"""[제안] T54·AC-06: 같은 HTTP 계약을 mock·임시 PostgreSQL에서 검사해요."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core import media
from app.core.constants import MAX_PHOTO_BYTES, MAX_POST_BYTES
from app.core.auth import issue_token
from app.core.db import transaction
from app.mock import feed, seed, store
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


def scope(client, actor, child_id, value):
    return client.patch(f"{BASE}/children/{child_id}/photo-scope", headers=actor, json={"photo_scope": value})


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
                 f"{BASE}/posts/{own['id']}", own["photos"][0]["file_url"], f"{BASE}/children/{seed.CHILD}/photo-scope"):
        err(client.get(path, headers=headers), 404, "NOT_FOUND")
    err(create(client, headers), 404, "NOT_FOUND")
    err(create(client, headers, root=ORG), 404, "NOT_FOUND")
    err(create(client, headers, data=b"invalid"), 404, "NOT_FOUND")
    err(scope(client, headers, seed.CHILD, "org"), 404, "NOT_FOUND")


@pytest.mark.parametrize("lane,value,expected", [(CLASS, "family", False), (CLASS, "class", True),
    (CLASS, "org", True), (ORG, "family", False), (ORG, "class", False), (ORG, "org", True)])
def test_photo_scope_filters_all_surfaces_and_uploader_always_sees(client, parent, parent_other, lane, value, expected):
    assert scope(client, parent, seed.CHILD, value).status_code == 200
    own = post(client, parent_other, root=lane, tags=[[seed.CHILD], []])
    guarded = own["photos"][0]
    # 올린 사람은 family에도 보이고, 그 아이 보호자도 보여요.
    for actor in (parent, parent_other):
        assert client.get(guarded["file_url"], headers=actor).status_code == 200
    # 같은 반의 다른 보호자로 검사해요(노을 보호자는 올린 사람이라 별도 계정 사용).
    login = next(u["login_id"] for u in seed.USERS if u["role"] == "parent" and u["id"] not in (seed.PARENT, seed.PARENT_OTHER))
    from tests.integration.api.conftest import _login
    viewer = _login(client, login)
    detail = client.get(f"{BASE}/posts/{own['id']}", headers=viewer).json()["post"]
    listing = client.get(lane + "/posts", headers=viewer).json()["items"]
    listed = next(p for p in listing if p["id"] == own["id"])
    album = client.get(lane + "/albums", headers=viewer).json()
    assert len(detail["photos"]) == len(listed["photos"]) == (2 if expected else 1)
    assert (guarded["id"] in {p["id"] for p in album["items"]}) is expected
    response = client.get(guarded["file_url"], headers=viewer)
    assert response.status_code == (200 if expected else 404)
    assert all("child_ids" not in p for p in detail["photos"])


def test_scope_changes_apply_to_old_photos_immediately_and_all_tagged_children_must_allow(client, parent, parent_other, teacher):
    own = post(client, parent, root=ORG, tags=[[seed.CHILD, seed.demo_id("503")]])
    url = own["photos"][0]["file_url"]
    err(client.get(url, headers=teacher), 404, "NOT_FOUND")
    assert scope(client, parent, seed.CHILD, "org").status_code == 200
    err(client.get(url, headers=teacher), 404, "NOT_FOUND")
    assert scope(client, parent_other, seed.demo_id("503"), "org").status_code == 200
    assert client.get(url, headers=teacher).status_code == 200
    assert scope(client, parent, seed.CHILD, "family").status_code == 200
    err(client.get(url, headers=teacher), 404, "NOT_FOUND")
    detail = client.get(f"{BASE}/posts/{own['id']}", headers=teacher).json()["post"]
    assert detail["photos"] == []


@pytest.mark.parametrize("actor", ["parent_other", "teacher", "director"])
def test_only_current_child_guardian_can_read_or_change_scope(client, parent, actor, request, feed_backend):
    path = f"{BASE}/children/{seed.CHILD}/photo-scope"
    assert client.get(path, headers=parent).json()["photo_scope"] == "family"
    headers = request.getfixturevalue(actor)
    err(client.get(path, headers=headers), 403, "FORBIDDEN")
    err(scope(client, headers, seed.CHILD, "org"), 403, "FORBIDDEN")
    assert scope(client, parent, seed.CHILD, "org").status_code == 200
    changes = [e for e in audit(feed_backend) if e["action"] == "photo_scope_changed"]
    assert len(changes) == 1 and changes[0]["detail"]["before"] == "family"
    assert changes[0]["detail"]["after"] == "org"
    unlink(feed_backend, seed.CHILD, seed.PARENT)
    err(scope(client, parent, seed.CHILD, "class"), 403, "FORBIDDEN")


def test_last_guardian_update_wins_and_filter_only_own_child(client, parent, parent_other, feed_backend):
    if feed_backend == "mock":
        child = store.state().children[seed.CHILD]
        child.guardian_ids = [*child.guardian_ids, seed.PARENT_OTHER]
    else:
        with transaction() as connection:
            connection.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:user,'other')"),
                               {"org": seed.ORG, "child": seed.CHILD, "user": seed.PARENT_OTHER})
    assert scope(client, parent, seed.CHILD, "org").status_code == 200
    assert scope(client, parent_other, seed.CHILD, "family").status_code == 200
    assert client.get(f"{BASE}/children/{seed.CHILD}/photo-scope", headers=parent).json()["photo_scope"] == "family"
    own = post(client, parent, tags=[[seed.CHILD], []])
    result = client.get(CLASS + "/albums", headers=parent, params={"child_id": str(seed.CHILD)}).json()
    assert own["photos"][0]["id"] in {p["id"] for p in result["items"]}
    assert own["photos"][1]["id"] not in {p["id"] for p in result["items"]}
    err(client.get(CLASS + "/albums", headers=parent, params={"child_id": str(seed.CHILD_OTHER)}), 403, "FORBIDDEN")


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


@pytest.mark.parametrize("signature,kind", [(b"\xff\xd8\xff", "image/jpeg"), (b"RIFFxxxxWEBP", "image/webp")])
def test_format_uses_signature_even_with_misleading_filename_and_mime(client, parent, signature, kind):
    own = post(client, parent, data=signature + b"[TEST] synthetic signature")
    result = client.get(own["photos"][0]["file_url"], headers=parent)
    assert result.status_code == 200 and result.headers["content-type"] == kind


def test_exact_five_mb_is_accepted_and_tags_do_not_leak_hidden_count(client, parent, teacher):
    data = seed.feed_png()
    own = post(client, parent, root=ORG, data=data + b"x" * (MAX_PHOTO_BYTES-len(data)), tags=[[seed.CHILD]])
    assert own["photos"][0]["size_bytes"] == MAX_PHOTO_BYTES
    assert client.get(own["photos"][0]["file_url"], headers=parent).content == data + b"x" * (MAX_PHOTO_BYTES-len(data))
    before = client.get(ORG + "/albums", headers=teacher).json()
    assert own["photos"][0]["id"] not in {p["id"] for p in before["items"]}
    assert scope(client, parent, seed.CHILD, "org").status_code == 200
    after = client.get(ORG + "/albums", headers=teacher).json()
    assert after["total"] == before["total"] + 1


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


def test_neighborhood_photos_include_other_families_at_every_scope(client, parent, parent_other):
    peer = neighbor(client)
    own = post(client, parent, root=ORG, tags=[[], [seed.CHILD], [seed.CHILD, seed.CHILD_OTHER], [seed.CHILD_OTHER]])
    assert share(client, parent, own["id"]).status_code == 200
    for value in ("family", "class", "org"):
        assert scope(client, parent, seed.CHILD, value).status_code == 200
        assert scope(client, parent_other, seed.CHILD_OTHER, value).status_code == 200
        visible = next(p for p in client.get(NEIGHBORHOOD, headers=peer).json()["items"] if p["id"] == own["id"])
        assert visible["photos"] == own["photos"]
        assert len(client.get(f"{BASE}/posts/{own['id']}", headers=parent).json()["post"]["photos"]) == 4
        for photo in own["photos"]:
            response = client.get(photo["file_url"], headers=peer)
            assert response.status_code == 200 and response.content == seed.feed_png()
            assert response.headers["cache-control"] == "private, no-store"


def test_neighborhood_photos_do_not_filter_by_authors_guardian_links(client, parent, feed_backend):
    peer = neighbor(client)
    own = post(client, parent, root=ORG, tags=[[seed.CHILD], []])
    assert share(client, parent, own["id"]).status_code == 200
    assert client.get(own["photos"][0]["file_url"], headers=peer).status_code == 200
    unlink(feed_backend, seed.CHILD, seed.PARENT)
    visible = next(p for p in client.get(NEIGHBORHOOD, headers=peer).json()["items"] if p["id"] == own["id"])
    assert visible["photos"] == own["photos"]
    for photo in own["photos"]:
        assert client.get(photo["file_url"], headers=peer).status_code == 200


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
            connection.execute(text("UPDATE children SET photo_scope='family' WHERE id=:id"), {"id": seed.demo_id("503")})
            connection.execute(text("DELETE FROM feed_posts WHERE id=:id"), {"id": seed.demo_id("e05")})
            seed_demo(connection)
            assert connection.scalar(text("SELECT photo_scope FROM children WHERE id=:id"), {"id": seed.demo_id("503")}) == "family"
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


@pytest.mark.parametrize("change", ["hidden", "deleted", "scope", "missing"])
def test_growth_video_rechecks_every_source_and_expires_queued_and_done(client, parent, parent_other, director,
                                                                     video_queue, feed_backend, monkeypatch, change):
    from app.core import growth_videos
    scope(client, parent_other, seed.demo_id("503"), "org")
    own = post(client, parent_other, root=ORG, tags=[[seed.CHILD, seed.demo_id("503")]] * 3)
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
    elif change == "scope":
        assert scope(client, parent_other, seed.demo_id("503"), "family").status_code == 200
    else:
        photo = backend.feed.file(backend.users.get_user(seed.PARENT), UUID(own["photos"][0]["id"]))
        media.remove(photo["storage_path"])
    url = f"{BASE}/growth-videos/{video_id}"
    assert client.get(url + "/file", headers=parent).status_code == 404
    detail = client.get(url, headers=parent).json()
    assert detail["status"] == "expired" and detail["file_url"] is None and "다시" in detail["error"]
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
    assert rows["items"][0]["author_label"] == backend.users.get_user(seed.PARENT).display_name
    assert rows["items"][1]["author_label"] == seed.NEIGHBORHOOD_NAME + " 학부모"
    assert rows["items"][2]["author_label"] == backend.users.get_user(seed.PARENT_OTHER).display_name
    foreign = client.get(path, headers=peer).json()["items"]
    assert foreign[0]["author_label"] == "가상 햇살유치원 학부모"
    assert foreign[1]["author_label"] == backend.users.get_user(seed.NEIGHBORHOOD_PARENT).display_name
    assert all(set(c) == {"id", "post_id", "body", "created_at", "author_label", "can_delete"} for c in foreign)
    page = client.get(path, headers=parent, params={"page": 2, "size": 1}).json()
    assert page["total"] == 3 and page["items"] == [rows["items"][1]]
    assert client.get(path, headers=peer, params={"page": 10**30}).json()["items"] == []
    for body in ("", " \t\n", "가" * 1001, None):
        err(client.post(path, headers=peer, json={"body": body}), 422, "VALIDATION_FAILED")
    for params in ({"page": 0}, {"size": 101}):
        err(client.get(path, headers=peer, params=params), 422, "VALIDATION_FAILED")
    notices = [n for n in client.get(BASE + "/notifications", headers=parent).json()["items"] if n["kind"] == "feed_comment"]
    assert len(notices) == 2
    assert all(n["title"] == "내 글에 새 댓글이 달렸어요" and n["body"] is None
               and n["subject_type"] == "feed_post" and n["subject_id"] == own["id"] for n in notices)
    assert not [n for n in client.get(BASE + "/notifications", headers=peer).json()["items"] if n["kind"] == "feed_comment"]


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
            assert store.state().feed_comments[UUID(c["id"])]["deleted_at"]
        else:
            with transaction() as connection:
                assert connection.scalar(text("SELECT deleted_at FROM feed_comments WHERE id=:id"), {"id": c["id"]})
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
