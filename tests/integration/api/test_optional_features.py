"""[TEST] 선택 API 27개는 닫고 필수 피드·예약·내 정보·보낸 알림장 대표 사진은 유지해요."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.api.routes import qa_reset, qa_sandbox
from app.core import config, media
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err
from tests.integration.api import test_note_activities as activities
from tests.integration.api.test_daily_notes import batch, confirm_all
from tests.integration.api.test_resources import note_list


@pytest.fixture(params=["mock", "db"])
def optional_photo_env(request, monkeypatch, tmp_path):
    from app import backend
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.daily_notes import notes
        from app.modules.photos import class_photos
    else:
        from app.mock import store as users, notes, class_photos
    for name, module in dict(users=users, notes=notes, class_photos=class_photos).items():
        monkeypatch.setattr(backend, name, module)
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    return request.param


def sent_cover(client, teacher, mode):
    key = activities.file_photo(mode)
    response = activities.submit(client, teacher, activity_items=[activities.item(cover_photo_id=key)])
    assert response.status_code == 202, response.text
    confirm_all(client, teacher, note_list(client, teacher).json()["items"])
    response = client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert response.status_code == 200 and response.json()["sent_count"] == 20
    return f"{BASE}/class-photos/{key}/file"


def test_disabled_optional_sent_cover_file_still_visible(
        client, teacher, director, parent, optional_photo_env, monkeypatch):
    path = sent_cover(client, teacher, optional_photo_env)
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=False))
    notes = client.get(BASE + "/daily-notes", headers=parent, params={"date": batch()["note_date"]}).json()["items"]
    assert notes[0]["photos"][0]["file_url"] == path
    original = media.path(f"[TEST]/{notes[0]['photos'][0]['photo_id']}.jpg").read_bytes()
    for actor in (teacher, director, parent):
        response = client.get(path, headers=actor)
        assert response.status_code == 200 and response.content == original
        assert response.headers["cache-control"] == "private, no-store"


def test_disabled_optional_noncover_and_unsent_files_stay_hidden(
        client, teacher, parent, optional_photo_env, monkeypatch):
    key = activities.file_photo(optional_photo_env)
    assert activities.submit(client, teacher, activity_items=[activities.item(cover_photo_id=key)]).status_code == 202
    published = activities.file_photo(optional_photo_env, status="published")
    # 실제 공개 사진에 내 아이 얼굴을 연결해 기존 파일 권한이 있음을 먼저 확인해요.
    face = {"id": uuid4(), "photo_id": UUID(published), "org_id": seed.ORG,
            "child_id": seed.CHILD, "box": [0, 0, 10, 10], "det": 1., "embedding": None, "decision": "auto",
            "candidates": [], "decided_by": None, "decided_at": None}
    if optional_photo_env == "mock":
        store.state().class_photo_faces[face["id"]] = face
    else:
        with transaction() as connection:
            connection.execute(text("""INSERT INTO class_photo_faces
                (id,photo_id,org_id,child_id,box,det,decision)
                VALUES (:id,:photo_id,:org_id,:child_id,'[0,0,10,10]',1,'auto')"""), face)
    assert client.get(f"{BASE}/class-photos/{published}/file", headers=parent).status_code == 200
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=False))
    for photo in (key, published):
        for actor in (teacher, parent):
            err(client.get(f"{BASE}/class-photos/{photo}/file", headers=actor), 404, "NOT_FOUND")
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=True))
    assert client.get(f"{BASE}/class-photos/{published}/file", headers=parent).status_code == 200


def test_disabled_optional_cover_keeps_child_org_and_removed_scope(
        client, teacher, parent_other, teacher_other, optional_photo_env, monkeypatch):
    path = sent_cover(client, teacher, optional_photo_env)
    foreign = client.post(BASE + "/auth/login", json={"login_id": "neighbor01", "password": seed.DEMO_PASSWORD})
    assert foreign.status_code == 200, foreign.text
    outsider = {"Authorization": "Bearer " + foreign.json()["access_token"]}
    # 같은 반 다른 아이에게만 발송됐으면 현재 보호자 관계가 있어도 열 수 없어요.
    if optional_photo_env == "mock":
        for note in store.state().notes.values():
            if note.child_id == seed.demo_id("503"):
                note.status = "ready"
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE daily_notes SET status='ready' WHERE child_id=:id"),
                               {"id": seed.demo_id("503")})
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=False))
    for actor in (parent_other, teacher_other, outsider):
        err(client.get(path, headers=actor), 404, "NOT_FOUND")
    key = UUID(path.split("/")[-2])
    if optional_photo_env == "mock":
        store.state().class_photos[key]["status"] = "removed"
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE class_photos SET status='removed' WHERE id=:id"), {"id": key})
    err(client.get(path, headers=teacher), 404, "NOT_FOUND")


@pytest.mark.parametrize("method,path,actor", [
    ("POST", "/classrooms/{id}/class-photos", "teacher"),
    ("GET", "/classrooms/{id}/class-photos", "teacher"),
    ("PATCH", "/class-photos/{id}/faces/{id}", "teacher"),
    ("POST", "/classrooms/{id}/class-photos/publish", "teacher"),
    ("DELETE", "/class-photos/{id}", "teacher"),
    ("GET", "/class-photos", "parent"),
    ("POST", "/consultations/{id}/recordings", "teacher"),
    ("GET", "/consultations/{id}/note", "teacher"),
    ("PATCH", "/consultations/{id}/note", "teacher"),
    ("POST", "/consultations/{id}/join", "parent"),
    ("GET", "/classrooms/{id}/missed", "parent"),
    ("POST", "/classrooms/{id}/missed/read", "parent"),
    ("GET", "/classrooms/{id}/meetups", "parent"),
    ("POST", "/classrooms/{id}/meetups", "parent"),
    ("PUT", "/class-meetups/{id}/rsvp", "parent"),
    ("POST", "/class-meetups/{id}/fix", "parent"),
    ("POST", "/class-meetups/{id}/cancel", "parent"),
    ("GET", "/bus/routes", "teacher"),
    ("POST", "/bus/routes/{id}/runs", "teacher"),
    ("POST", "/bus/runs/{id}/positions", "teacher"),
    ("POST", "/bus/runs/{id}/end", "teacher"),
    ("GET", "/children/{id}/bus", "parent"),
    ("GET", "/feed/neighborhood", "parent"),
    ("PATCH", "/posts/{id}/neighborhood", "parent"),
    ("POST", "/children/{id}/growth-videos", "parent"),
    ("GET", "/children/{id}/growth-videos", "parent"),
    ("GET", "/growth-videos/{id}", "parent"),
    ("GET", "/growth-videos/{id}/file", "parent"),
    ("POST", "/classrooms/{id}/note-activities/suggest", "teacher"),
])
def test_disabled_optional_routes(client, request, monkeypatch, method, path, actor):
    headers = request.getfixturevalue(actor)
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=False))
    path = path.format(id=seed.CHILD if "/children/" in path else seed.CLASS_STAR)
    err(client.request(method, BASE + path, headers=headers), 404, "NOT_FOUND")


@pytest.mark.parametrize("value,enabled", [
    (None, True), ("true", True), ("false", False),
    ("", None), ("1", None), ("0", None), ("True", None), ("False", None), (" true ", None), ("typo", None),
])
def test_settings_info_and_required_routes(client, parent, monkeypatch, tmp_path, value, enabled):
    if value is None:
        monkeypatch.delenv("OPTIONAL_FEATURES", raising=False)
    else:
        monkeypatch.setenv("OPTIONAL_FEATURES", value)
    if enabled is None:
        with pytest.raises(ValueError, match="OPTIONAL_FEATURES"):
            config.load_settings()
        return
    settings = replace(config.load_settings(), qa_tools=True)
    assert settings.optional_features is enabled
    for module in (config, qa_reset, qa_sandbox):
        monkeypatch.setattr(module, "settings", settings)
    monkeypatch.setattr(media, "settings", replace(settings, media_dir=str(tmp_path)))
    response = client.get(BASE + "/qa/info")
    assert response.status_code == 200, response.text
    assert response.json()["optional_features"] is enabled
    for path in ("/me", "/requests?type=consultation", f"/classrooms/{seed.CLASS_STAR}/posts",
                 f"/organizations/{seed.ORG}/posts", "/meal-photos?from=2026-12-01&to=2026-12-01"):
        response = client.get(BASE + path, headers=parent)
        assert response.status_code == 200, response.text
    # 필수 피드 사진 업로드·파일·얼굴 조회도 꺼진 상태에서 실제로 이용할 수 있어요.
    response = client.post(BASE + f"/classrooms/{seed.CLASS_STAR}/posts", headers=parent,
                           data={"body": "[TEST] 필수 피드 사진"},
                           files={"files": ("test.png", seed.feed_png(), "image/png")})
    assert response.status_code == 201, response.text
    photo = response.json()["post"]["photos"][0]
    assert client.get(photo["file_url"], headers=parent).content == seed.feed_png()
    assert client.get(BASE + f"/photos/{photo['id']}/faces", headers=parent).status_code == 200
    # 같은 앱 인스턴스에서 다시 켜고 꺼도 요청마다 현재 설정을 읽어요.
    for flag in (True, False, True):
        monkeypatch.setattr(config, "settings", replace(settings, optional_features=flag))
        response = client.get(BASE + "/feed/neighborhood", headers=parent)
        assert response.status_code == (200 if flag else 404), response.text


def test_disabled_switch_blocks_video_mode_only(client, parent, monkeypatch):
    # 꺼지면 상담 방식을 화상으로 못 바꿔요. 검사는 예약 조회보다 먼저라 없는 예약도 422예요(#442 영민 리뷰).
    path = f"{BASE}/consultations/{uuid4()}/mode"
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=False))
    err(client.patch(path, headers=parent, json={"mode": "video"}), 422, "VALIDATION_FAILED")
    err(client.patch(path, headers=parent, json={"mode": "in_person"}), 404, "NOT_FOUND")
    monkeypatch.setattr(config, "settings", replace(config.settings, optional_features=True))
    err(client.patch(path, headers=parent, json={"mode": "video"}), 404, "NOT_FOUND")
