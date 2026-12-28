"""[TEST] 선생님 하루 둘째 훑기: 아이 화면에서 기록 쓰고 지우기, 오늘 케어, 가정통신문 올리기, 원 소식을 PostgreSQL 위에서 눌러 본다."""

import pytest
from urllib.parse import urlsplit

from app.mock import seed
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.fixture
def client(db_client):
    return db_client


@pytest.mark.parametrize("width", [390, 1280])
def test_teacher_child_care_notice_and_feed(web, client, width):
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": width, "height": 844})
    page.set_default_timeout(20000)
    rejected = []

    def forward(route):
        req = route.request
        path = urlsplit(req.url).path
        if path.endswith("/stream") or path.endswith("/telemetry/screens"):
            return route.fulfill(status=204)
        headers = {"Authorization": req.headers.get("authorization", "")}
        ctype = req.headers.get("content-type", "application/json")
        res = client.request(req.method, path, params=urlsplit(req.url).query, content=req.post_data_buffer,
                             headers={**headers, "Content-Type": ctype})
        if req.method != "GET":
            writes.append((req.method, path, None))
        if res.status_code >= 400 and "/auth/" not in path and not (path.endswith("/delivery") and res.status_code == 404):
            rejected.append((req.method, path, res.status_code, res.text[:160]))
        return route.fulfill(status=res.status_code, body=res.content if res.status_code != 204 else b"",
                             content_type=res.headers.get("content-type", "application/json"))

    page.route("http://localhost/api/**", forward)
    open_page("teacher", "/teacher/home")
    # 1) 아이 화면: 기록 쓰기 → 목록에 보임 → 지우기
    page.goto(f"http://localhost/teacher/child?id={seed.CHILD}")
    page.get_by_role("button", name="+ 기록").click()
    page.get_by_role("textbox", name="관찰 기록").fill("[TEST] 오늘 그림을 그렸어요.")
    page.get_by_role("dialog").get_by_role("button", name="저장").click()
    page.get_by_text("1명 저장했어요").wait_for()
    page.get_by_role("button", name="닫기").click()
    page.get_by_text("[TEST] 오늘 그림을 그렸어요.").wait_for()
    page.get_by_role("button", name="기록 지우기").first.click()
    page.get_by_role("button", name="지우기 확인").click()
    page.get_by_text("[TEST] 오늘 그림을 그렸어요.").wait_for(state="detached")
    assert any(w[0] == "DELETE" and "/records/" in w[1] for w in writes)
    # 2) 오늘 케어: 줄이 있으면 열어서 처리 버튼을 끝까지 누른다
    page.goto("http://localhost/teacher/care")
    page.wait_for_timeout(1200)
    rows = page.locator("main button.li")
    if rows.count():
        rows.first.click()
        page.get_by_role("dialog").wait_for()
        page.get_by_role("dialog").locator("button.b1").click()
        page.wait_for_timeout(1000)
        assert any(w[0] == "POST" and w[1].endswith("/care-decisions") for w in writes)
    # 3) 가정통신문 올리기
    page.goto("http://localhost/teacher/notices")
    page.get_by_role("button", name="자료 올리기").click()
    body = "# [TEST] 12월 소풍 안내\n\n12월 30일(화)에 가까운 공원으로 소풍을 가요. 준비물은 도시락과 물병이에요.\n".encode()
    page.get_by_label("자료 파일 고르기").set_input_files({"name": "공지.md", "mimeType": "text/markdown", "buffer": body})
    page.get_by_label("적용 시작일").fill("2026-12-28")
    title = page.get_by_role("dialog").get_by_label("제목")
    assert title.input_value() == "공지"  # 파일 이름으로 미리 채워요
    title.fill("[TEST] 소풍 안내")
    page.get_by_role("dialog").get_by_role("button", name="올리기", exact=True).click()
    page.get_by_text("로 올렸어요").first.wait_for()
    page.get_by_role("button", name="완료").click()
    page.locator("a.li", has_text="[TEST] 소풍 안내").wait_for()
    # 4) 원 소식·전체·말투 기억이 열리는지
    for path in ("/teacher/feed", "/teacher/all", "/teacher/memory", "/teacher/calendar"):
        page.goto("http://localhost" + path)
        page.wait_for_timeout(800)
        assert "불러오지 못했어요" not in page.locator("body").inner_text(), path
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), path
    assert not rejected, rejected
