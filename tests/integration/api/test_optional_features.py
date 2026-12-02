"""[TEST] 선택 API 28개만 닫고 필수 피드·예약·내 정보는 유지해요."""

from dataclasses import replace
from uuid import uuid4

import pytest

from app.api.routes import qa_reset, qa_sandbox
from app.core import config, media
from app.mock import seed
from tests.integration.api.helpers import BASE, err


@pytest.mark.parametrize("method,path,actor", [
    ("POST", "/classrooms/{id}/class-photos", "teacher"),
    ("GET", "/classrooms/{id}/class-photos", "teacher"),
    ("PATCH", "/class-photos/{id}/faces/{id}", "teacher"),
    ("POST", "/classrooms/{id}/class-photos/publish", "teacher"),
    ("GET", "/class-photos", "parent"),
    ("GET", "/class-photos/{id}/file", "parent"),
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
