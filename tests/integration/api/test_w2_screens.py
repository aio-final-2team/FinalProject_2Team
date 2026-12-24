"""[TEST] 선생님의 '내 AI 기억' 화면. 서버 응답은 시험이 정해 준 모양을 써요."""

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
                row(3, "rejection_reason", "거절 이유: wrong_fact", "wrong_fact")]
    rules = [dict(id=str(uuid4()), reason_code="tone", rule_text="[TEST] 인사말을 먼저 써요", rule_json={},
                  status="active", created_at=AT)]
    page.route("**/api/v1/memories*", lambda r: r.fulfill(json=memory_page(memories, [], rules, None, 1, 100, "-created_at")))
    open_page("teacher", "/teacher/memory")
    page.get_by_text("[TEST] 문장 끝을 해요체로 써요").wait_for()
    screen = page.locator("main").last.inner_text()
    assert "[TEST] 답은 짧게 써요" in screen and "[TEST] 인사말을 먼저 써요" in screen
    assert "사실이 달라요" in screen and "wrong_fact" not in screen
