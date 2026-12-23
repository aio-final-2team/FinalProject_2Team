"""[TEST] 선생님 하루 화면(알림장 만들기·확인)을 빌드한 웹으로 누르는 시험. 모의 서버."""

import json
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

from app import backend
from app.mock import notes as mock_notes, seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_daily_notes import batch
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.fixture
def day(web, client, teacher, monkeypatch):
    monkeypatch.setattr(backend, "users", store)
    monkeypatch.setattr(backend, "notes", mock_notes)
    page, open_page, writes, _ = web
    page.set_default_timeout(15000)

    def forward(route):
        req = route.request
        path = urlsplit(req.url).path
        if path.endswith("/stream") or path.endswith("/telemetry/screens"):
            return route.fulfill(status=204)
        res = client.request(req.method, path, params=urlsplit(req.url).query, content=req.post_data,
                             headers={"Authorization": req.headers.get("authorization", ""), "Content-Type": "application/json"})
        if req.method != "GET":
            writes.append((req.method, path, req.post_data_json if req.post_data else None))
        body = res.content if res.status_code != 204 else b""
        return route.fulfill(status=res.status_code, body=body, content_type=res.headers.get("content-type", "application/json"))

    page.route("http://localhost/api/**", forward)
    return page, open_page, writes


def test_long_child_records_are_not_cut_by_the_screen(day, client, teacher):
    """AUDIT 3번: 아이 기록을 500자에서 자르지 않는다. 화면은 아이 메모를 보내지 않고 서버가 기록 전체를 읽는다."""
    page, open_page, writes = day
    for part in ("[TEST] " + "가" * 300, "[TEST] " + "나" * 300, "[TEST] 맨 끝 알레르기 기록"):
        res = client.post(f"{BASE}/classrooms/{seed.CLASS_STAR}/records", headers=teacher,
                          json={"child_id": str(seed.CHILD), "body": part})
        assert res.status_code == 201, res.text
    open_page("teacher", "/teacher/notes?step=activity")
    page.get_by_role("button", name="활동 직접 쓰기").click()
    page.get_by_role("textbox", name="오늘 반 활동", exact=True).fill("[TEST] 산책")
    page.get_by_role("button", name="직접 쓴 활동으로 초안 만들기").click()
    page.wait_for_url("**/teacher/notes/check")
    drafts = [w for w in writes if w[0] == "POST" and w[1] == f"{BASE}/daily-notes/drafts"]
    assert len(drafts) == 1 and drafts[0][2]["child_memos"] == []
    notes = client.get(f"{BASE}/daily-notes", headers=teacher,
                       params={"date": batch()["note_date"], "classroom_id": str(seed.CLASS_STAR)}).json()["items"]
    child, = [n for n in notes if n["child_id"] == str(seed.CHILD)]
    assert "맨 끝 알레르기 기록" in next(i["value"] for i in child["content"]["items"] if i["key"] == "child")
