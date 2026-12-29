"""[TEST] 선생님의 '내 AI 기억'과 알림 미루는 시간 화면. 서버 응답은 시험이 정해 준 모양을 써요."""

from uuid import uuid4

from app.core.memory_rules import memory_page
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

AT = "2026-12-18T15:00:00+09:00"


def row(number, kind, content, reason_code=None):
    return dict(id=number, kind=kind, content=content, reason_code=reason_code, structured={}, created_at=AT,
                child_id=None, child_name=None, confirm_status="confirmed", confirmed_at=None)


def test_teacher_sees_what_is_remembered(web):
    page, open_page, *_ = web
    memories = [row(1, "tone", "[TEST] 문장 끝을 해요체로 써요"), row(2, "preference", "[TEST] 답은 짧게 써요"),
                {**row(3, "rejection_reason", "거절 이유: wrong_fact", "wrong_fact"), "structured": {"reason_generated": True}}]
    rules = [dict(id=str(uuid4()), reason_code="tone", rule_text="[TEST] 인사말을 먼저 써요", rule_json={},
                  status="active", created_at=AT)]
    page.route("**/api/v1/memories*", lambda r: r.fulfill(json=memory_page(memories, [], rules, None, 1, 100, "-created_at")))
    open_page("teacher", "/teacher/memory")
    page.get_by_text("[TEST] 문장 끝을 해요체로 써요").wait_for()
    # 지금 쓰는 기억만 먼저 보이고, 바로 쓰지 않는 선호와 거절한 이유는 접혀 있어요
    first = page.locator("main").last.inner_text()
    assert "문의 답장과 알림장 초안을 쓸 때 최근 것부터 참고해요" in first and "[TEST] 답은 짧게 써요" not in first
    page.get_by_role("button", name="아직 쓰지 않는 기억 2개 보기").click()
    screen = page.locator("main").last.inner_text()
    assert "[TEST] 답은 짧게 써요" in screen and "[TEST] 인사말을 먼저 써요" in screen
    assert "사실이 달라요" in screen and "wrong_fact" not in screen


def test_quiet_hours_are_not_read_as_receiving_hours(web):
    page, open_page, *_ = web
    page.route("**/api/v1/me/notification-settings",
               lambda r: r.fulfill(json={"quiet_start": "18:30", "quiet_end": "08:00"}))
    # 알림 미루는 시간은 홈의 알림에서만 들어가요. 전체 메뉴에는 없어요
    open_page("teacher", "/teacher/all")
    page.get_by_text("바쁜 시간", exact=True).first.wait_for()
    assert not page.get_by_text("알림 미루는 시간", exact=True).count()
    open_page("teacher", "/teacher/notifications")
    page.get_by_text("알림 미루는 시간", exact=True).wait_for()
    assert "알림 받는 시간" not in page.locator("body").inner_text()
    page.get_by_text("알림 미루는 시간", exact=True).click()
    page.get_by_role("heading", name="알림 미루는 시간", exact=True).wait_for()
    page.wait_for_function("[...document.querySelectorAll('input[type=time]')].map((i) => i.value).join() === '18:30,08:00'")
    assert "알림 받는 시간" not in page.locator("body").inner_text()
