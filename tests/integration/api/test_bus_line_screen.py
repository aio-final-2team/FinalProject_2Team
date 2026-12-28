"""[TEST] 학부모 홈 통학버스: 운행 중일 때만 본문 맨 위에 카드가 뜨고, 누르면 우리 정류장까지의 줄 위 버스 자리가 보인다. /parent/bus는 같은 줄을 한 화면으로. 폭 390·1280."""

import re
from datetime import datetime, timedelta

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


def card(page):
    return page.locator("main").get_by_role("button", name=re.compile("^통학버스"))


def middle(box, axis="y", size="height"):
    return box[axis] + box[size] / 2


def check_line(area):
    """첫 정류장을 떠나 둘째와 셋째 사이(1.4)에 있는 버스와, 우리 정류장까지만 있는 줄"""
    area.get_by_text(re.compile(r"우리 정류장에 \d\d:\d\d쯤 도착해요")).wait_for()
    rows = area.get_by_role("listitem")
    assert [rows.nth(i).locator(".bstops-n").inner_text() for i in range(rows.count())] == NAMES[:4]
    assert [i for i in range(rows.count()) if "우리 정류장" in rows.nth(i).inner_text()] == [3]
    times = [rows.nth(i).locator("time").inner_text() for i in range(rows.count())]
    assert re.fullmatch(r"\d\d:\d\d 출발", times[0]) and re.fullmatch(r"\d\d:\d\d 도착", times[1])
    assert all(re.fullmatch(r"\d\d:\d\d쯤", t) for t in times[2:])
    places = [middle(rows.nth(i).bounding_box()) for i in range(rows.count())]
    at = (middle(area.locator(".busdot").bounding_box()) - places[0]) / ROW
    assert 1.38 < at < 1.6  # 서버 자리 1.4에서 화면을 연 사이 조금 더 갔을 수 있다


def test_running_bus_shows_card_and_stop_line(live, run):
    page, open_page, _ = live
    run(0, 1, 1.4)
    open_page("parent", "/parent/home")
    c = card(page)
    c.wait_for()
    page.get_by_role("heading", name="오늘 알림장", exact=True).wait_for()
    title = c.get_by_text(re.compile(r"^\d+분 뒤 도착$"))
    assert title.evaluate("e => getComputedStyle(e).fontSize") == "21px"
    assert re.search(r"\d\d:\d\d쯤", c.inner_text()) and f"{NAMES[1]} 지나는 중" in c.inner_text()
    assert c.evaluate("e => e === document.querySelector('main').firstElementChild")  # 본문 맨 위
    assert not page.locator("header.hero").get_by_text("도착").count()  # 머리에는 버스가 없다
    dots = c.locator(".buscard-l i")
    assert dots.count() == 4  # 우리 정류장까지만
    bus_x = middle(c.locator(".busdot").bounding_box(), "x", "width")
    assert middle(dots.nth(1).bounding_box(), "x", "width") < bus_x < middle(dots.nth(2).bounding_box(), "x", "width")
    now, bus = page.evaluate("""() => { const p = document.createElement('i'); p.style.color = 'var(--now)';
        document.querySelector('.pv2').append(p); const c = getComputedStyle(p).color; p.remove();
        return [c, getComputedStyle(document.querySelector('.busdot')).backgroundColor]; }""")
    assert now == bus  # 버스는 우리 파랑
    private(page)

    c.click()
    sheet = page.get_by_role("dialog", name=f"{NAMES[2]}으로 가고 있어요")
    check_line(sheet)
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


def test_no_card_when_bus_is_not_running(live):
    page, open_page, _ = live
    with page.expect_response(re.compile(r"/children/[^/]+/bus$")) as res:
        open_page("parent", "/parent/home")
    assert res.value.json()["running"] is False
    page.get_by_role("heading", name="오늘 알림장", exact=True).wait_for()
    assert not card(page).count()


def test_bus_page_running(live, run):
    page, open_page, _ = live
    run(0, 1, 1.4)
    open_page("parent", "/parent/bus")
    page.get_by_role("heading", name=f"{NAMES[2]}으로 가고 있어요").wait_for()
    check_line(page.locator("main"))
    assert not page.get_by_text("최근 위치가 늦게 들어오고 있어요").count()
    private(page)


def test_bus_page_before_the_run_names_stops_only(live, monkeypatch):
    page, open_page, _ = live
    monkeypatch.setattr(rules, "now", lambda: datetime(2026, 12, 23, 7, 0, tzinfo=rules.KST))  # 수요일 등원 전
    open_page("parent", "/parent/bus")
    main = page.locator("main")
    main.get_by_text("운행이 시작되면 버스 자리를 보여 드려요").wait_for()
    rows = main.get_by_role("listitem")
    assert [rows.nth(i).inner_text().split("\n")[0] for i in range(rows.count())] == NAMES[:4]
    assert [i for i in range(rows.count()) if "우리 정류장" in rows.nth(i).inner_text()] == [3]
    assert not main.locator("time, .busdot").count() and not re.search(r"\d\d:\d\d", main.inner_text())
    private(page)


def test_waiting_for_first_position(live, run):
    page, open_page, _ = live
    open_page("parent", "/parent/home")
    card(page).get_by_text("버스 위치를 받고 있어요").wait_for()
    assert not card(page).locator(".busdot").count()
    card(page).click()
    sheet = page.get_by_role("dialog", name="버스 위치를 받고 있어요")
    sheet.wait_for()
    assert sheet.get_by_role("listitem").count() == 4 and not sheet.locator(".busdot").count()


def test_late_position_and_arrival_are_told(live, run, monkeypatch):
    page, open_page, _ = live
    run(0, 1)
    now = rules.now
    with monkeypatch.context() as later:
        later.setattr(rules, "now", lambda: now() + timedelta(minutes=4))
        open_page("parent", "/parent/home")
        card(page).get_by_text("위치가 잠시 늦어요").wait_for()
        page.goto(page.url.replace("/parent/home", "/parent/bus"))
        page.get_by_text("최근 위치가 늦게 들어오고 있어요").wait_for()
    run(2, 3, 3.5)  # 우리 정류장을 지나서도 줄은 우리 정류장까지만
    open_page("parent", "/parent/home")
    card(page).get_by_text("우리 정류장에 왔어요").wait_for()
    card(page).click()
    page.get_by_role("dialog", name="버스가 우리 정류장에 왔어요").wait_for()
    assert page.get_by_role("dialog").get_by_role("listitem").count() == 4
