"""[TEST] 내 상담 제목은 받은함과 같고, 제목은 가린 첫 줄 40자만 보여주고 둘째 줄과 검토 사유 원문은 숨긴다."""

from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from agents.guardrails.sensitive import mask_sensitive
from app.mock import seed
from tests.integration.api.test_mt_rvw_inbox import CARD, OTHER, SECOND, result, review, scene as scene
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

MY_CARDS = "**/cards?assignee=me&kind=consult_slots&*"


@pytest.mark.parametrize("width", [390, 1280])
def test_consultation_titles_and_missing_card(scene, width):
    page, start, reviews, card, _, _, writes = scene
    page.set_viewport_size({"width": width, "height": 844})
    card.update(child_name="하늘", requester_name="하늘이 보호자", title="12/18 상담 희망", request_id=None)
    missing = str(uuid4())
    reviews.extend([review(), review(SECOND, OTHER), review(str(uuid4()), missing)])
    # 신청에서 만든 카드는 첫 줄을 그대로 제목에 담는다. 목록 순서도 검토 순서와 다르다.
    raw = "[TEST] 010-1234-5678 상담 희망 — 아이의 원 생활과 집에서의 모습을 함께 이야기하고 싶어요.\n[TEST] 본문 두 번째 줄은 검토함에 복사하지 않아요."
    first_line = mask_sensitive(raw.split("\n")[0])[:40]
    request = dict(card, id=OTHER, child_name="바다", requester_name="바다 아빠",
                   request_id=str(uuid4()), title=first_line, status_label="확인 필요")
    reads = []

    def listing(route):
        reads.append(parse_qs(urlsplit(route.request.url).query))
        route.fulfill(json=result([request, card]))

    # StaffLayout의 받은함 건수 요청(filter=...)은 기존 응답 대역에 맡긴다.
    page.route(MY_CARDS, listing)
    details = []
    page.on("request", lambda req: details.append(req.url) if "/cards/" in urlsplit(req.url).path else None)
    start("teacher")
    detail = page.get_by_role("article")
    rows = page.get_by_role("region", name="검토 목록").get_by_role("button")
    expected = ["하늘 · 하늘이 보호자 — 12/18 상담 희망", f"바다 · 바다 아빠 — {first_line}",
                f"상담 시간 확인 · 카드 {missing[:8]}"]
    detail.wait_for()
    assert rows.locator("b").all_text_contents() == expected, "검토 목록에 이름과 받은함 제목이 없음"
    for i, title in enumerate(expected):
        rows.nth(i).click()
        assert detail.get_by_role("heading").text_content() == title
        screen = page.locator("body").inner_text()
        assert first_line in screen and "010-1234-5678" not in screen
        assert raw not in screen and raw.split("\n")[1] not in screen
        assert "H6" not in screen and "uncertain" not in screen
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert detail.get_by_text("재점검을 누르면 이 업무가 다시 처리 대기 상태로 돌아가요.", exact=True).is_visible()
    assert reads == [dict(assignee=["me"], kind=["consult_slots"], page=["1"], size=["100"])]
    assert not details and not writes
    # 받은함도 서버의 40자 제목을 그대로 쓴다. 웹에서 추가 말줄임표나 줄 제한은 없다.
    page.route("**/cards?filter=uncertain*", lambda r: r.fulfill(json=dict(result([request, card]), counts={}, type_counts={})))
    start("teacher", "/teacher/old/inbox?filter=judge")
    inbox_title = page.locator(f'a[href^="/teacher/old/inbox/{OTHER}"]')
    assert first_line in inbox_title.text_content()
    assert first_line == mask_sensitive(raw.split("\n")[0])[:40]
    assert not first_line.endswith(("…", "..."))


def test_previous_assignee_and_failed_refresh_hide_titles(scene):
    page, start, reviews, card, _, _, writes = scene
    reviews.append(review())
    card.update(child_name="하늘", requester_name="하늘이 보호자", title="12/18 상담 희망", request_id=None)
    old = dict(card, assignee={"id": str(seed.TEACHER_OTHER)}, child_name="이전 아이")
    page.route(MY_CARDS, lambda route: route.fulfill(json=result([old])))
    start("teacher")
    heading = page.get_by_role("article").get_by_role("heading")
    fallback = f"상담 시간 확인 · 카드 {CARD[:8]}"
    assert heading.inner_text() == fallback
    assert "이전 아이" not in page.locator("body").inner_text()
    reload_button = page.get_by_role("button", name="다시 불러오기")
    page.route(MY_CARDS, lambda route: route.fulfill(json=result([card])))
    reload_button.click()
    page.get_by_role("heading", name="하늘 · 하늘이 보호자 — 12/18 상담 희망", exact=True).wait_for()
    page.route(MY_CARDS, lambda route: route.fulfill(status=503, json={}))
    reload_button.click()
    page.get_by_role("heading", name=fallback, exact=True).wait_for()
    assert "하늘" not in page.locator("body").inner_text() and not writes
