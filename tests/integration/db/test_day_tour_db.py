"""[TEST] 선생님 하루를 임시 PostgreSQL 위에서 처음부터 끝까지 눌러 본다: 기록 남기기 → 알림장 만들기 → 보내기 → 보낸 알림장."""

import pytest
from urllib.parse import urlsplit

from app.mock import seed
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.fixture
def client(db_client):
    return db_client


@pytest.mark.parametrize("width", [390, 1280])
def test_teacher_day_from_record_to_sent_note(web, client, width):
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": width, "height": 844})
    page.set_default_timeout(20000)
    rejected = []

    def forward(route):
        req = route.request
        path = urlsplit(req.url).path
        if path.endswith("/stream") or path.endswith("/telemetry/screens"):
            return route.fulfill(status=204)
        res = client.request(req.method, path, params=urlsplit(req.url).query, content=req.post_data,
                             headers={"Authorization": req.headers.get("authorization", ""), "Content-Type": "application/json"})
        if req.method != "GET":
            writes.append((req.method, path, req.post_data_json if req.post_data else None))
        # 앱 알림 발송 결과(delivery)가 아직 없으면 서버가 404를 주고, 화면은 그 경우 아무것도 보이지 않는 것이 맞다
        if res.status_code >= 400 and "/auth/" not in path and not (path.endswith("/delivery") and res.status_code == 404):
            rejected.append((req.method, path, res.status_code, res.text[:160]))
        return route.fulfill(status=res.status_code, body=res.content if res.status_code != 204 else b"",
                             content_type=res.headers.get("content-type", "application/json"))

    page.route("http://localhost/api/**", forward)
    open_page("teacher", "/teacher/home")
    # 1) 홈 [+] → 기록 남기기
    page.get_by_role("button", name="기록 남기기").click()
    page.get_by_role("dialog", name="기록 남기기").wait_for()
    page.get_by_role("dialog").get_by_role("button", name="기록 없음").first.click()
    page.get_by_role("textbox", name="관찰 기록").fill("[TEST] 블록을 높이 쌓았어요.")
    page.get_by_role("dialog").get_by_role("button", name="저장").click()
    page.get_by_text("1명 저장했어요").wait_for()
    assert [w for w in writes if w[0] == "POST" and w[1].endswith("/records")]
    page.get_by_role("button", name="닫기").click()
    # 2) 알림장 직접 쓴 활동으로 만들기
    page.goto("http://localhost/teacher/notes?step=activity")
    # 오늘 사진이 없으면 활동 후보를 못 만드니 직접 쓰는 칸이 바로 열린다
    page.get_by_role("textbox", name="오늘 반 활동", exact=True).fill("[TEST] 산책을 했어요.")
    page.get_by_role("button", name="직접 쓴 활동으로 초안 만들기").click()
    page.wait_for_url("**/teacher/notes/check", timeout=60000)
    # 3) 짚은 아이는 한 명씩, 나머지는 묶어서 [N명 확인했어요]로 마친 뒤 반 전체에 보내기
    send = page.get_by_role("button", name="명에게 보내기").first  # 확인이 남으면 꺼져 있다
    page.get_by_text("모두 확인하면 보낼 수 있어요").wait_for()  # 알림장을 다 불러온 뒤부터 짚은 아이가 있는지 본다
    for _ in range(30):
        if send.count() and send.is_enabled():
            break
        first = page.get_by_role("region", name="아이별 확인 사유")
        if first.count():
            first.locator("button.li").first.click()
            first.get_by_role("button", name="확인했어요").click()
        else:
            page.get_by_role("button", name="명 확인했어요").first.click()
        page.wait_for_timeout(600)
        page.get_by_role("button", name="확인 저장 중").wait_for(state="detached")  # 아이마다 이어서 저장하는 동안은 기다린다
    send.click()
    ask = page.get_by_role("dialog", name="알림장 보내기 확인")
    ask.wait_for()
    page.wait_for_timeout(500)  # 창이 다 올라온 뒤부터 누름을 받는다
    ask.get_by_role("button", name="명에게 보내기").click()
    page.wait_for_url("**/teacher/notes/history**", timeout=30000)
    page.get_by_text("명에게 보냄").wait_for()
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth")
    assert not rejected, rejected
