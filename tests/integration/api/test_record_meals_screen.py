"""[TEST] 오늘 점심의 모든 음식을 390·1280 화면에서 고르고 기록한다."""

from datetime import datetime
from pathlib import Path

import pytest

from app.core.schedule import KST
from app.mock import seed
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

SHOTS = Path("Docs/QA/assets/화면/2026-12-29_E3")
FOODS = ["볶음밥", "미역국", "배추김치", "두부조림", "사과", "우유", "버섯, 채소볶음"]


@pytest.mark.parametrize("width", [390, 1280])
def test_today_lunch_buttons_and_saved_selection(web, width):
    page, open_page, writes, _ = web
    page.set_viewport_size(dict(width=width, height=900))
    today = datetime.now(KST).date().isoformat()
    day = dict(date=today, meals=[dict(meal="점심", status="confirmed", dishes=[
        dict(name=name, marks="⑤", numbers=[5], names={"5": "대두"}) for name in FOODS])], missing=[])
    response = {"items": [day]}
    page.route("**/api/v1/meals?*", lambda r: r.fulfill(json=response))
    page.route("**/api/v1/calendar?*", lambda r: r.fulfill(json={"items": []}))
    page.route("**/api/v1/classrooms/*/children*", lambda r: r.fulfill(json={"items": [
        dict(id=str(seed.CHILDREN[0]["id"]), display_name="[TEST] 아이", classroom_id=str(seed.CHILDREN[0]["classroom_id"]))]}))
    page.route("**/api/v1/classrooms/*/records?*", lambda r: r.fulfill(json={"items": [], "quick_options": [
        dict(key="help", label="친구 도와줌", source="common")]}))
    page.route("**/api/v1/classrooms/*/records", lambda r: (
        writes.append((r.request.method, r.request.url, r.request.post_data_json)), r.fulfill(json={"id": "test"})))

    def show():
        open_page("teacher", "/teacher/old/records")
        page.get_by_role("button", name="[TEST] 아이", exact=True).click()
        page.get_by_role("button", name="친구 도와줌", exact=True).wait_for()

    show()
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.wait_for_function("getComputedStyle(document.querySelector('[role=dialog]')).opacity === '1'")
    page.screenshot(path=str(SHOTS / f"W16-{width}.png"), full_page=True, animations="disabled")
    buttons = page.get_by_role("group", name="오늘", exact=True).get_by_role("button").all_text_contents()
    assert [label for label in buttons if label.endswith(" 잘 먹음")] == [f"{name} 잘 먹음" for name in FOODS]
    for name in FOODS[:2]:
        page.get_by_role("button", name=f"{name} 잘 먹음", exact=True).click()
    page.get_by_role("button", name="기록 남기기", exact=True).click()
    page.get_by_text("[TEST] 아이 기록을 저장했어요", exact=True).wait_for()
    assert writes[-1][2]["body"] == "볶음밥 잘 먹음, 미역국 잘 먹음"
    for status in ("pending", "unread", None, "absent", "tomorrow"):
        response["items"] = [] if status == "absent" else [{**day,
            "date": "2099-01-01" if status == "tomorrow" else today,
            "meals": [{**day["meals"][0], "status": status}]}]
        show()
        assert not page.get_by_role("button", name="볶음밥 잘 먹음", exact=True).count()
        assert not page.get_by_role("button", name="미역국 잘 먹음", exact=True).count()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
