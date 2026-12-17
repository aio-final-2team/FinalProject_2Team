"""[TEST] 같은 API 바이트·권한을 유지하며 여섯 미디어 종류를 암호화해요."""

from dataclasses import replace
from hashlib import sha256
from importlib import import_module
from types import SimpleNamespace
from uuid import UUID

import pytest

from agents import consultations as analysis
from app import backend
from app.core import config, consultation_notes, field_crypto, growth_videos, media, note_activities
from app.core.db import transaction
from app.maintenance import pii_media
from app.mock import seed
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.db.test_class_photos import auth, created, photo_env as photo_env

BASE = "/api/v1"


@pytest.fixture(params=["legacy", "a"])
def encrypted_env(photo_env, request, monkeypatch, tmp_path):
    mode, client = photo_env
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=request.param))
    monkeypatch.setattr(consultation_notes, "settings", replace(consultation_notes.settings, consultation_analyzer="stub"))
    names = {"feed": "feed.feed", "growth_videos": "feed.growth_videos", "photos": "photos.photos",
             "consultation_notes": "consultations.notes"}
    for name, module in names.items():
        target = f"app.mock.{name}" if mode == "mock" else f"app.modules.{module}"
        monkeypatch.setattr(backend, name, import_module(target))
    return SimpleNamespace(mode=mode, client=client, root=tmp_path)


def assert_download(response, original, kind, cache="private, no-store"):
    assert response.status_code == 200, response.text
    assert response.content == original
    assert response.headers["content-type"] == kind
    assert int(response.headers["content-length"]) == len(original)
    assert response.headers["cache-control"] == cache
    assert response.headers["content-disposition"] == "inline"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_all_media_writers_downloads_and_denied_reads(encrypted_env, monkeypatch):
    ctx, expected = encrypted_env, {}
    client = ctx.client
    profile = seed.profile_photo(seed.CHILD).read_bytes()
    profile_url = f"{BASE}/children/{seed.CHILD}/profile-photo"
    assert_download(client.get(profile_url, headers=auth(seed.PARENT)), profile, "image/jpeg", "private, max-age=3600")
    meal = next(m for m in seed.meal_photos() if m["date"] == "2026-11-27")
    meal_url = f"{BASE}/meal-photos/2026-11-27/file"
    assert_download(client.get(meal_url, headers=auth()), meal["path"].read_bytes(), "image/webp", "private, max-age=3600")
    cleaned = media.clean(profile)
    photo = created((ctx.mode, client))
    saved = backend.class_photos.file(backend.users.get_user(seed.TEACHER), UUID(photo["id"]))
    expected[saved["storage_path"]] = ("media.class_photo", cleaned)
    class_url = f"{BASE}/class-photos/{photo['id']}/file"
    assert_download(client.get(class_url, headers=auth()), cleaned, "image/jpeg")
    assert saved["sha256"] == sha256(cleaned).hexdigest()
    # 썸네일 생성에도 암호문 대신 복호화한 사진이 들어가요.
    assert note_activities.photo_jpeg(saved).startswith(b"\xff\xd8\xff")

    response = client.post(f"{BASE}/classrooms/{seed.CLASS_STAR}/posts", headers=auth(seed.PARENT),
                           files=[("files", ("[TEST].jpg", profile, "image/jpeg")) for _ in range(3)],
                           data={"body": "[TEST] 암호화 확인", "child_ids": "[]"})
    assert response.status_code == 201, response.text
    photos = response.json()["post"]["photos"]
    user = backend.users.get_user(seed.PARENT)
    for item in photos:
        row = backend.feed.file(user, UUID(item["id"]))
        expected[row["storage_path"]] = ("media.feed_photo", cleaned)
        assert row["sha256"] == sha256(cleaned).hexdigest()
        assert_download(client.get(item["file_url"], headers=auth(seed.PARENT)), cleaned, "image/jpeg")
    # 영상 자료의 아이 태그는 기존 쓰기 창구로 넣어요. 사람의 얼굴 확인과 별개인 파일 시험 준비예요.
    if ctx.mode == "mock":
        from app.mock import store
        for item in photos:
            store.state().feed_photos[UUID(item["id"])]["child_ids"] = [seed.CHILD]
    else:
        from sqlalchemy import text
        with transaction() as connection:
            for item in photos:
                connection.execute(text("INSERT INTO feed_photo_children(org_id,photo_id,child_id) VALUES (:org,:photo,:child) "
                                        "ON CONFLICT DO NOTHING"),
                                   dict(org=seed.ORG, photo=UUID(item["id"]), child=seed.CHILD))
    # 기존 시드 사진 대신 위에서 올린 세 장으로 원본 바이트를 대조해요.
    monkeypatch.setattr(growth_videos, "MAX_PHOTOS", 3)
    video, _ = growth_videos.create(user, seed.CHILD)
    original_video = b"\x00\x00\x00\x18ftypisom[TEST]"
    def encode(paths, output):
        assert all(p.read_bytes() == cleaned for p in paths)
        output.write_bytes(original_video)
    monkeypatch.setattr(growth_videos, "encode", encode)
    growth_videos.run(video["id"])
    with backend.growth_videos.session(seed.CHILD) as videos:
        rendered = videos.get(video["id"])
    assert rendered["status"] == "done"
    expected[rendered["storage_path"]] = ("media.growth_video", original_video)
    video_url = f"{BASE}/growth-videos/{video['id']}/file"
    assert_download(client.get(video_url, headers=auth(seed.PARENT)), original_video, "video/mp4")

    engine = None if ctx.mode == "mock" else request_engine()
    bid, _ = booking(SimpleNamespace(engine=engine))
    original_audio = (analysis.FIXTURES / "consult-01.mp3").read_bytes()
    teacher = backend.users.get_user(seed.TEACHER)
    uploaded = consultation_notes.upload(teacher, bid, original_audio, True)
    with backend.consultation_notes.edit(teacher, bid) as box:
        note = box["note"].copy()
    assert uploaded["status"] == "pending"
    expected[note["audio_path"]] = ("media.consultation_audio", original_audio)
    assert consultation_notes.analyze(note)["ai_original"]["transcript"]
    wav = b"RIFF\x00\x00\x00\x00WAVE[TEST]"
    wav_name = media.save(wav, {"extension": "wav"}, field="media.consultation_audio")
    expected[wav_name] = ("media.consultation_audio", wav)

    for name, (field, original) in expected.items():
        assert media.path(name).read_bytes().startswith(field_crypto.FILE_MAGIC)
        assert media.read(name, field=field) == original
    for path in ctx.root.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert data.startswith(field_crypto.FILE_MAGIC), path
            assert not data.startswith((b"\xff\xd8\xff", b"RIFF")) and data[4:8] != b"ftyp"
    def denied_read(*args, **kwargs):
        pytest.fail("[TEST] 권한 거절 전에 미디어를 읽었어요")
    monkeypatch.setattr(media, "read", denied_read)
    from app.api.routes import photos as photo_routes
    monkeypatch.setattr(photo_routes, "decrypt_bytes", denied_read)
    assert client.get(class_url, headers=auth(seed.PARENT_OTHER)).status_code == 404
    assert client.get(profile_url, headers=auth(seed.TEACHER_OTHER)).status_code == 404
    assert client.get(video_url, headers=auth(seed.TEACHER)).status_code == 403
    assert client.get(photos[0]["file_url"], headers=auth(seed.TEACHER)).status_code == 403
    for url in (class_url, profile_url, video_url, meal_url, photos[0]["file_url"]):
        assert client.get(url).status_code == 401


def request_engine():
    from app.core.db import get_engine
    return get_engine()


def test_database_media_catalog_drives_offline_conversion(encrypted_env):
    if encrypted_env.mode == "mock":
        pytest.skip("[TEST] DB 경로 목록은 DB 저장소에서 검사해요")
    with transaction() as connection:
        known = pii_media.references(connection)
    assert known and {next(iter(fields)) for fields in known.values()} >= {
        "media.profile_photo", "media.meal_photo", "media.feed_photo"}
    assert pii_media.convert("encrypt", known) == dict(converted=0, skipped=len(known), failed=0)
    assert pii_media.convert("decrypt", known) == dict(converted=len(known), skipped=0, failed=0)
    assert pii_media.convert("encrypt", known) == dict(converted=len(known), skipped=0, failed=0)
