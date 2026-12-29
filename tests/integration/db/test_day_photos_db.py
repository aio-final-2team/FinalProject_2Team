"""[TEST] 선생님 사진 흐름을 PostgreSQL 위에서 눌러 본다: 올리기 → 얼굴 확인 화면 → 오늘 사진 → 크게 보기에서 지우기."""

import io
from urllib.parse import urlsplit

import pytest
from PIL import Image

from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.fixture
def client(db_client):
    return db_client


def jpeg(color):
    out = io.BytesIO()
    Image.new("RGB", (640, 480), color).save(out, "JPEG")
    return out.getvalue()


@pytest.mark.parametrize("width", [390, 1280])
def test_upload_photo_then_delete_it(web, client, width):
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": width, "height": 844})
    page.set_default_timeout(20000)
    rejected = []

    def forward(route):
        req = route.request
        path = urlsplit(req.url).path
        if path.endswith("/stream") or path.endswith("/telemetry/screens"):
            return route.fulfill(status=204)
        res = client.request(req.method, path, params=urlsplit(req.url).query, content=req.post_data_buffer,
                             headers={"Authorization": req.headers.get("authorization", ""),
                                      "Content-Type": req.headers.get("content-type", "application/json")})
        if req.method != "GET":
            writes.append((req.method, path, None))
        if res.status_code >= 400 and "/auth/" not in path and not (path.endswith("/delivery") and res.status_code == 404):
            rejected.append((req.method, path, res.status_code, res.text[:160]))
        return route.fulfill(status=res.status_code, body=res.content if res.status_code != 204 else b"",
                             content_type=res.headers.get("content-type", "application/json"))

    page.route("http://localhost/api/**", forward)
    open_page("teacher", "/teacher/photos")
    page.get_by_role("button", name="기록 남기기").first.click() if page.get_by_role("button", name="기록 남기기").count() else None
    page.goto("http://localhost/teacher/home?record=1")
    page.get_by_role("dialog").get_by_role("tab", name="사진 올리기").click()
    page.get_by_label("사진 고르기").set_input_files([
        {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": jpeg("red")},
        {"name": "b.jpg", "mimeType": "image/jpeg", "buffer": jpeg("blue")}])
    page.get_by_role("button", name="장 올리기").click()
    page.wait_for_url("**/teacher/photos")  # 올린 뒤엔 사진 화면으로 가고, 얼굴 확인은 거기서 한다
    assert any(w[0] == "POST" and w[1].endswith("/class-photos") for w in writes)
    page.goto("http://localhost/teacher/photos")
    page.wait_for_timeout(2500)
    assert "불러오지 못했어요" not in page.locator("body").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # 한 가지 색으로 만든 시험 사진은 흐린 사진으로 빠져 접혀 있어요
    page.get_by_role("region", name="오늘 사진", exact=True).get_by_role("button", name="보기", exact=True).click()
    page.locator('main button:has(img[style*="aspect-ratio"])').first.click()
    page.get_by_role("dialog", name="사진 크게 보기").wait_for()
    page.get_by_role("button", name="이 사진 지우기").click()
    page.get_by_role("alertdialog").get_by_role("button", name="지우기", exact=True).click()
    page.wait_for_timeout(1500)
    assert any(w[0] == "DELETE" and "/class-photos/" in w[1] for w in writes)
    assert not rejected, rejected
