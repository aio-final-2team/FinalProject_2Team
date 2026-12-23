"""[TEST] 선생님 하루 화면을 하나씩 열어 보고, 서버가 거절한 요청·불러오지 못했다는 글·가로로 넘치는 화면을 찾는다."""

import json
from urllib.parse import urlsplit

import pytest

from app.mock import seed
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

ROUTES = ["/teacher/home", "/teacher/all", "/teacher/care", "/teacher/child?id=" + str(seed.CHILD), "/teacher/notes", "/teacher/notes?step=activity",
          "/teacher/notes/check", "/teacher/notes/history", "/teacher/notes/past", "/teacher/photos", "/teacher/photos/faces",
          "/teacher/feed", "/teacher/notices", "/teacher/class", "/teacher/calendar", "/teacher/memory", "/teacher/me",
          "/teacher/notify-settings", "/teacher/class-consents", "/teacher/class-faces", "/teacher/join-requests", "/teacher/busy",
          "/teacher/notifications", "/teacher/checks", "/teacher/inbox", "/teacher/consults", "/teacher/ask", "/teacher/home?record=1"]
BAD = ("불러오지 못했어요", "없는 화면이에요", "문제가 생겼어요", "undefined", "NaN", "[object")


@pytest.mark.parametrize("width", [390, 1280])
def test_every_day_screen_opens_without_server_rejections(web, client, width):
    page, open_page, _, _ = web
    page.set_viewport_size({"width": width, "height": 844})
    page.set_default_timeout(15000)
    rejected, console = [], []

    def forward(route):
        req = route.request
        path = urlsplit(req.url).path
        if path.endswith("/stream") or path.endswith("/telemetry/screens"):
            return route.fulfill(status=204)
        res = client.request(req.method, path, params=urlsplit(req.url).query, content=req.post_data,
                             headers={"Authorization": req.headers.get("authorization", ""), "Content-Type": "application/json"})
        if res.status_code >= 400 and "/auth/" not in path:
            rejected.append((req.method, path, urlsplit(req.url).query[:80], res.status_code, res.text[:120]))
        return route.fulfill(status=res.status_code, body=res.content if res.status_code != 204 else b"",
                             content_type=res.headers.get("content-type", "application/json"))

    page.route("http://localhost/api/**", forward)
    page.on("pageerror", lambda e: console.append(str(e)[:160]))
    open_page("teacher", "/teacher/home")
    problems = []
    for path in ROUTES:
        before = len(rejected)
        page.goto("http://localhost" + path)
        page.locator("#root > *").first.wait_for()
        page.wait_for_timeout(1200)
        text = page.locator("body").inner_text()
        for bad in BAD:
            if bad in text:
                problems.append((path, "화면 글", bad))
        if not page.evaluate("document.documentElement.scrollWidth <= innerWidth"):
            problems.append((path, "가로로 넘침", page.evaluate("document.documentElement.scrollWidth")))
        for item in rejected[before:]:
            problems.append((path, "서버가 거절", item))
    problems += [("pageerror", e) for e in console]
    print("\n[SWEEP]", json.dumps(problems, ensure_ascii=False, indent=1, default=str))
    assert not problems, problems
