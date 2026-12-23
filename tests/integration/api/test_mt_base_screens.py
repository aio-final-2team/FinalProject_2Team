"""[TEST] 화면 기록은 로그인한 역할과 화면 코드, 최초 조회의 최종 결과만 받는다."""

import logging
from unittest.mock import Mock

from app.core import access_log

URL = "/api/v1/telemetry/screens"
SECRET = "[TEST] /teacher/notes/private?name=비공개"


def test_screen_event(client, director, teacher, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    store = Mock()
    monkeypatch.setattr(access_log, "record_access", store)
    payload = dict(platform="app", route_kind=[12, 1], failed=False, overview=True)
    assert client.post(URL, headers=director, json=payload).status_code == 204
    assert client.post(URL, headers=teacher, json=dict(payload, platform="web", failed=True, overview=False)).status_code == 204
    assert client.post(URL, headers=teacher, json=dict(payload, route_kind=SECRET)).status_code == 422
    assert client.post(URL, json=payload).status_code == 401
    assert "role=director route_kind=12.1 platform=app entries=1 failures=0" in caplog.text
    assert "role=teacher route_kind=12.1 platform=web entries=1 failures=1" in caplog.text
    assert SECRET not in caplog.text + str(store.call_args_list)
    store.assert_called_once()
    assert store.call_args.kwargs["user"].role == "director"
    assert store.call_args.kwargs["resource_id"] == "app" and store.call_args.kwargs["result"] == "ok"
