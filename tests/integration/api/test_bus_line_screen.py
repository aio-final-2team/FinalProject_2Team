"""[TEST] 학부모 홈 통학버스: 운행 중일 때만 머리에 칩이 뜨고, 누르면 정류장 줄 위 버스 자리가 보인다. 폭 390·1280."""

import re
from datetime import timedelta

import pytest

from app import backend
from app.core import bus as rules
from app.mock import bus as mock_bus, notifications as mock_notifications, seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_m732_screens import live as live, private
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

NAMES = [s["name"] for s in seed.BUS_STOPS]  # 등원 방향 순서. 하늘이 정류장은 넷째(가상 놀이터)
ROW = 56


@pytest.fixture
def run(live, client, teacher, monkeypatch):
    """등원 모의 운행을 시작하고, 정류장 번호(1.4 = 둘째와 셋째 사이 40%)로 위치를 보내는 함수를 준다."""
    monkeypatch.setattr(backend, "bus", mock_bus)
    monkeypatch.setattr(backend, "notifications", mock_notifications)
    started = client.post(f"{BASE}/bus/routes/{seed.BUS_ROUTE}/runs", headers=teacher, json={"direction": "inbound"})
    assert started.status_code == 201, started.text
    url = f"{BASE}/bus/runs/{started.json()['id']}"

    def move(*places):
        for at in places:
            a, b = seed.BUS_STOPS[int(at)], seed.BUS_STOPS[min(int(at) + 1, len(NAMES) - 1)]
            point = {k: a[k] + (b[k] - a[k]) * (at - int(at)) for k in ("latitude", "longitude")}
            assert client.post(f"{url}/positions", headers=teacher, json=point).status_code == 200

    yield move
    client.post(f"{url}/end", headers=teacher)


def chip(page):
    return page.locator("header.hero").get_by_role("button", name=re.compile("^통학버스"))


def middle(box, axis="y", size="height"):
    return box[axis] + box[size] / 2


def test_running_bus_shows_chip_and_stop_line(live, run):
    page, open_page, _ = live
    run(0, 1, 1.4)
    open_page("parent", "/parent/home")
    c = chip(page)
    c.wait_for()
    assert re.search(r"\d\d:\d\d\s*도착", c.inner_text()) and f"{NAMES[1]} 지나는 중" in c.inner_text().replace("\n", "")
    assert not page.locator(".card.bus, section.now").count()  # 본문에 버스 칸을 따로 두지 않는다
    hero, box = page.locator("header.hero").bounding_box(), c.bounding_box()
    title = page.get_by_role("heading", level=1).bounding_box()
    assert hero["y"] <= box["y"] and box["y"] + box["height"] <= hero["y"] + hero["height"]
    assert title["x"] + title["width"] <= box["x"] and box["x"] + box["width"] <= hero["x"] + hero["width"]
    dots = c.locator(".buschip-l i")
    assert dots.count() == 4  # 우리 정류장까지만
    bus_x = middle(c.locator(".busdot").bounding_box(), "x", "width")
    assert middle(dots.nth(1).bounding_box(), "x", "width") < bus_x < middle(dots.nth(2).bounding_box(), "x", "width")
    private(page)

    c.click()
    sheet = page.get_by_role("dialog", name=f"{NAMES[2]}으로 가고 있어요")
    sheet.get_by_text(re.compile(r"우리 정류장에 \d\d:\d\d쯤 도착해요")).wait_for()
    rows = sheet.get_by_role("listitem")
    assert [rows.nth(i).locator(".bstops-n").inner_text() for i in range(rows.count())] == NAMES
    assert [i for i in range(rows.count()) if "우리 정류장" in rows.nth(i).inner_text()] == [3]
    times = [rows.nth(i).locator("time").inner_text() for i in range(rows.count())]
    assert re.fullmatch(r"\d\d:\d\d 출발", times[0]) and re.fullmatch(r"\d\d:\d\d 도착", times[1])
    assert all(re.fullmatch(r"\d\d:\d\d쯤", t) for t in times[2:])
    places = [middle(rows.nth(i).bounding_box()) for i in range(rows.count())]
    at = (middle(sheet.locator(".busdot").bounding_box()) - places[0]) / ROW
    assert 1.38 < at < 1.6  # 서버 자리 1.4에서 화면을 연 사이 조금 더 갔을 수 있다
    assert sheet.get_by_role("button", name="닫기").evaluate("e => e === document.activeElement")
    private(page)
    page.keyboard.press("Escape")
    sheet.wait_for(state="detached")
    assert c.evaluate("e => e === document.activeElement")
    c.click()
    page.get_by_role("dialog").wait_for()
    page.mouse.click(5, 5)  # 바깥
    page.get_by_role("dialog").wait_for(state="detached")
    assert page.url.endswith("/parent/home")


def test_no_chip_when_bus_is_not_running(live):
    page, open_page, _ = live
    with page.expect_response(re.compile(r"/children/[^/]+/bus$")) as res:
        open_page("parent", "/parent/home")
    assert res.value.json() == {"running": False}
    page.get_by_role("heading", name="오늘 알림장", exact=True).wait_for()
    assert not chip(page).count()


def test_waiting_for_first_position(live, run):
    page, open_page, _ = live
    open_page("parent", "/parent/home")
    chip(page).get_by_text("버스 위치를 받고 있어요").wait_for()
    assert not chip(page).locator(".busdot").count()
    chip(page).click()
    sheet = page.get_by_role("dialog", name="버스 위치를 받고 있어요")
    sheet.wait_for()
    assert sheet.get_by_role("listitem").count() == len(NAMES) and not sheet.locator(".busdot").count()


def test_late_position_and_arrival_are_told(live, run, monkeypatch):
    page, open_page, _ = live
    run(0, 1)
    now = rules.now
    with monkeypatch.context() as later:
        later.setattr(rules, "now", lambda: now() + timedelta(minutes=4))
        open_page("parent", "/parent/home")
        chip(page).get_by_text("위치가 잠시 늦어요").wait_for()
    run(2, 3)
    page.reload()
    chip(page).get_by_text("우리 정류장에 왔어요").wait_for()
    chip(page).click()
    page.get_by_role("dialog", name="버스가 우리 정류장에 왔어요").wait_for()
