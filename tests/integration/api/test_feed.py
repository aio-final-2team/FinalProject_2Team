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
    else:
        store.reset()
        modules = store, feed
    for name, module in zip(("users", "feed"), modules, strict=True):
        monkeypatch.setattr(backend, name, module)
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


def test_seed_four_posts_five_photos_and_anonymous_rejection(client, parent, feed_backend):
    for root in (CLASS, ORG):
        assert client.get(root + "/posts", headers=parent).json()["total"] == 2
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


def meetup(client, parent, **changes):
    data = {"title": "[TEST] 반 모임", "place": "[TEST] 가상 공원", "date_from": "2026-12-01",
            "date_to": "2026-12-14", "duration_minutes": 60, "preference": "weekday_evening"} | changes
    return client.post(CLASS + "/meetups", headers=parent, json=data)


def meetup_url(row, action):
    return f"{BASE}/class-meetups/{row['id']}/{action}"


def test_meetup_candidates_avoid_calendar_and_dismissal_and_validate(client, parent, meetup_backend):
    from datetime import datetime, timedelta
    from tests.integration.api.test_calendar import add
    add(meetup_backend, "- 원 행사: 2026-12-01 ~ 2026-12-02", targets=[seed.CLASS_STAR])
    response = meetup(client, parent)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["attendance_count"] == 0 and row["attendees"] == [] and len(row["slots"]) == 3
    for slot in row["slots"]:
        start, end = (datetime.fromisoformat(slot[k]) for k in ("start_at", "end_at"))
        assert start.date().isoformat() >= "2026-12-03" and start.weekday() < 5
        assert end - start == timedelta(minutes=60)
        for t in seed.DISMISSAL_TIMES:
            dismissal = start.replace(hour=t.hour, minute=t.minute)
            assert end <= dismissal-timedelta(minutes=30) or start >= dismissal+timedelta(minutes=30)
    if meetup_backend == "db":
        with transaction() as connection:
            assert tuple(connection.scalar(text("SELECT dismissal_times FROM classrooms WHERE id=:id"),
                                           {"id": seed.CLASS_STAR})) == seed.DISMISSAL_TIMES
    for changes in ({"date_to": "2026-12-15"}, {"date_to": "2026-11-30"}, {"title": " "},
                    {"duration_minutes": 29}, {"duration_minutes": 181}, {"preference": "unknown"}):
        err(meetup(client, parent, **changes), 422, "VALIDATION_FAILED")


def test_meetup_empty_candidates_and_weekend_window(client, parent, meetup_backend):
    from tests.integration.api.test_calendar import add
    row = meetup(client, parent, date_from="2026-12-01", date_to="2026-12-01", preference="weekend_day").json()
    assert row["slots"] == [] and "다른 날짜" in row["notice"]
    add(meetup_backend, "- 원 행사: 2026-12-01 ~ 2026-12-14")
    row = meetup(client, parent).json()
    assert row["slots"] == [] and row["notice"]
    err(client.post(meetup_url(row, "fix"), headers=parent, json={"slot_id": str(uuid4())}), 422, "VALIDATION_FAILED")
    weekend = meetup(client, parent, date_from="2027-01-09", date_to="2027-01-10",
                     preference="weekend_day", duration_minutes=180).json()
    assert len(weekend["slots"]) == 3 and weekend["slots"][0]["start_at"] == "2027-01-09T10:00:00+09:00"


def test_meetup_only_yes_names_and_no_or_unanswered_counts_are_private(client, parent, parent_other, meetup_backend):
    row = meetup(client, parent).json()
    url = meetup_url(row, "rsvp")
    for answer in ("no", "yes", "yes", "no"):
        result = client.put(url, headers=parent_other, json={"attendance": answer})
        assert result.status_code == 200, result.text
        result = result.json()
        assert result["attendees"] == (["바다 보호자(노을)"] if answer == "yes" else [])
        assert result["attendance_count"] == int(answer == "yes")
        assert not any(key in result for key in ("rsvps", "no_count", "unanswered_count"))
    assert client.get(CLASS + "/meetups", headers=parent).json()["items"][0] == result
    if meetup_backend == "db":
        with transaction() as connection:
            assert connection.scalar(text("SELECT count(*) FROM class_meetup_rsvps WHERE meetup_id=:id AND updated_at IS NOT NULL"),
                                     {"id": UUID(row["id"])}) == 1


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
    from app.core import missed as rules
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

    monkeypatch.setattr(rules, "OpenAIModel", SummaryModel)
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
    assert len(payload) == 1 and payload[0]["body"] == "[TEST] 하늘이 [전화번호] [이메일] [주민등록번호] [계좌번호]"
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
    rows = [missed_post(mode, body=f"[TEST] 글 {i}") for i in range(53)]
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


def test_missed_summary_failure_and_calendar_conflicts_include_open_candidates(client, parent, missed_backend):
    from tests.integration.api.test_calendar import add
    mode, calls, model = missed_backend
    url = CLASS + "/missed"
    old = meetup(client, parent).json()
    client.post(url + "/read", headers=parent)
    opened, fixed, cancelled = [meetup(client, parent).json() for _ in range(3)]
    client.post(meetup_url(fixed, "fix"), headers=parent, json={"slot_id": fixed["slots"][0]["id"]})
    client.post(meetup_url(cancelled, "cancel"), headers=parent)
    add(mode, "- 원 행사 변경: 2026-12-01 ~ 2026-12-02", targets=[seed.CLASS_STAR])
    result = client.get(url, headers=parent).json()
    assert result["status"] == "empty" and calls == []
    conflicts = result["conflicts"]
    assert len(conflicts) == 4 and {c["meetup_id"] for c in conflicts} == {opened["id"], fixed["id"]}
    assert old["id"] not in {c["meetup_id"] for c in conflicts}
    assert {c["slot_id"] for c in conflicts if c["meetup_id"] == fixed["id"]} == {fixed["slots"][0]["id"]}
    assert all(c["events"][0]["title"] == "원 행사 변경" for c in conflicts)
    missed_post(mode)
    for bad in (RuntimeError("[TEST] 호출 실패"), {"summary": ["두", "줄"]}, {"summary": ["줄\n바꿈", "둘", "셋"]}):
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


def test_bus_running_only_child_view_and_numeric_eta_speed_fallback(client, parent, teacher, bus_backend):
    from datetime import timedelta
    from app.core import bus as rules
    url = f"{BASE}/children/{seed.CHILD}/bus"
    assert client.get(url, headers=parent).json() == {"running": False}
    run = bus_start(client, teacher)
    empty = client.get(url, headers=parent).json()
    assert empty["running"] and empty["status"] == "awaiting_position" and empty["estimated_arrival_at"] is None
    assert bus_position(client, teacher, run, 0).status_code == 200
    result = client.get(url, headers=parent).json()
    assert set(result) == {"running", "remaining_stop_count", "estimated_arrival_at", "last_position_at", "status"}
    assert result["remaining_stop_count"] == 3 and result["status"] == "running"
    assert "latitude" not in json.dumps(result) and "longitude" not in json.dumps(result)
    t = bus_backend[1][0]
    path = [{"id": uuid4(), "stop_order": i + 1, "latitude": 0., "longitude": lon} for i, lon in enumerate((0.01, 0.02))]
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
    assert client.get(f"{BASE}/children/{seed.demo_id('503')}/bus", headers=parent_other).json() == {"running": False}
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
    assert client.get(f"{BASE}/children/{seed.CHILD}/bus", headers=parent).json() == {"running": False}
    repeated = client.post(root + "/end", headers=teacher).json()
    assert datetime.fromisoformat(repeated.pop("ended_at")) == datetime.fromisoformat(summary["ended_at"])
    assert repeated == {k: v for k, v in summary.items() if k != "ended_at"}
    err(bus_position(client, teacher, run, 1), 409, "INVALID_TRANSITION")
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
