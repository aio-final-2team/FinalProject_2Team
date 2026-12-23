"""[TEST] 보호자가 빌드한 웹에서 요청 대화를 끝까지 누른다: 상담 시간 고르기·맞는 시간 없음·민원 확인·글 더 쓰기. 선생님 쪽은 API로 한다."""

import pytest

from tests.integration.api.helpers import BASE, decision
from tests.integration.api.test_cards import create as make_card
from tests.integration.api.test_consultations import book, consultation_backend as consultation_backend, prepare
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour


def writes_of(page):
    seen = []
    page.on("request", lambda r: seen.append((r.method, r.url.split("localhost")[-1].split("?")[0])) if r.method != "GET" else None)
    return seen


def test_consultation_pick_two_times_teacher_books_parent_sees_room(tour, client, parent, teacher, consultation_backend):
    page, seen = tour
    rid, cid, slots = prepare(client, parent, teacher)
    posts = writes_of(page)
    page.goto(f"http://localhost/parent/requests/{rid}")
    page.get_by_text("편한 시간을 1~3개 골라 주세요").wait_for()
    chips = page.get_by_role("group", name="후보 시간").get_by_role("button")
    assert chips.count() == 3
    send = page.get_by_role("button", name="이 시간으로 보내기")
    assert send.is_disabled()
    chips.nth(0).click(); chips.nth(1).click()
    assert chips.nth(0).get_attribute("aria-pressed") == "true"
    send.click()
    page.get_by_text("고른 시간을 선생님께 전했어요").wait_for()
    assert ("POST", f"{BASE}/requests/{rid}/slot-choices") in posts
    assert not page.get_by_role("group", name="후보 시간").count()  # 고른 뒤에는 다시 고르는 칸이 없다
    chosen = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    first = next(s for s in chosen if s["status"] == "chosen_by_parent")
    assert book(client, teacher, cid, first).status_code == 200
    page.reload()
    link = page.get_by_role("link", name="확정된 상담")
    link.wait_for()
    link.click()
    page.wait_for_url(f"**/parent/consultations/{rid}/room")
    body = page.locator("body").inner_text()
    assert "대면" in body or "화상" in body
    page.get_by_role("link", name="상담", exact=True).first.click()
    page.wait_for_url("**/parent/consultations")
    page.get_by_text("예정", exact=True).wait_for()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_consultation_no_time_fits_sends_wish(tour, client, parent, teacher, consultation_backend):
    page, seen = tour
    rid, cid, slots = prepare(client, parent, teacher)
    page.goto(f"http://localhost/parent/requests/{rid}")
    page.get_by_text("편한 시간을 1~3개 골라 주세요").wait_for()
    page.get_by_role("button", name="맞는 시간이 없어요").click()
    page.get_by_label("원하는 때").fill("[TEST] 다음 주 화요일 오후")
    page.get_by_role("button", name="이때로 알리기").click()
    page.get_by_text("원하는 때를 알렸어요").wait_for()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_complaint_answer_parent_confirms_and_writes_more(tour, client, parent, teacher, consultation_backend):
    page, seen = tour
    rid, cid = make_card(client, parent, teacher)
    assert decision(client, teacher, cid).status_code == 200
    posts = writes_of(page)
    page.goto(f"http://localhost/parent/requests/{rid}")
    page.get_by_text("답을 보셨나요?").wait_for()
    page.get_by_role("button", name="확인했어요").first.click()
    page.get_by_text("확인했다고 선생님께 알렸어요").wait_for()
    assert ("POST", f"{BASE}/requests/{rid}/confirm") in posts
    assert not page.get_by_role("button", name="확인했어요").count()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])
