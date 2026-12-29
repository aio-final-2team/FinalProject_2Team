"""[TEST] 같은 제목인 활동의 선택·수정·임시 저장은 후보 번호로만 이어진다."""

from pathlib import Path
from uuid import uuid4

import pytest

from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.mark.parametrize("width", [390, 1280])
def test_same_title_candidates_keep_only_the_second_edit(web, width):
    from playwright.sync_api import expect

    page, open_page, writes, _ = web
    page.set_viewport_size(dict(width=width, height=1000))
    photos = [str(uuid4()), str(uuid4())]
    generations = []
    page.route("**/api/v1/daily-notes?*", lambda r: r.fulfill(json={"items": [], "total": 0}))
    page.route("**/api/v1/classrooms/*/class-photos?*", lambda r: r.fulfill(json={
        "items": [dict(id=p, status="ready", file_url=f"/api/v1/class-photos/{p}/file", faces=[]) for p in photos],
        "children": [], "blurry": [], "review": [], "unclassified": []}))
    page.route("**/api/v1/class-photos/*/file", lambda r: r.fulfill(content_type="image/svg+xml", body=
               '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="80"><rect width="80" height="80" fill="#ddd"/><text y="40">[TEST]</text></svg>'))
    def suggest(route):
        rows = [dict(candidate_id=str(uuid4()), title="바깥 놀이", text=f"[TEST] {i + 1}번 사진의 원래 활동",
                     photo_ids=[p], cover_photo_id=p, sources=["photo"], confirmed=False, check_note="[TEST] 활동을 확인해 주세요")
                for i, p in enumerate(photos)]
        generations.append(rows)
        route.fulfill(json=dict(activities=rows, unused_photo_ids=[], skipped_photos=[], skipped_photo_count=0))
    page.route("**/api/v1/classrooms/*/note-activities/suggest", suggest)
    open_page("teacher", "/teacher/old/notes?view=today")
    page.get_by_role("button", name="대표 사진으로 고르기", exact=True).first.click()
    page.get_by_role("button", name="사진 속 활동 찾기", exact=True).click()
    cards = page.get_by_role("list", name="활동 후보").locator("li")
    cards.nth(1).get_by_role("button", name="고치기 ›", exact=True).click()
    page.get_by_role("textbox", name="바깥 놀이 고치기", exact=True).fill("[TEST] 둘째 사진만 고친 글")
    page.get_by_role("button", name="다 고쳤어요", exact=True).click()
    page.get_by_role("button", name="1개 활동 확정", exact=True).click()
    page.get_by_text("[TEST] 둘째 사진만 고친 글", exact=True).wait_for()
    page.get_by_role("button", name="이전", exact=True).click()
    cards.nth(1).get_by_text("[TEST] 둘째 사진만 고친 글", exact=True).wait_for()
    shots = Path("Docs/QA/assets/화면/2026-12-29_E3")
    shots.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(shots / f"W28-{width}.png"), full_page=True, animations="disabled")
    expect(cards.nth(0).get_by_role("checkbox")).to_have_attribute("aria-checked", "false")
    expect(cards.nth(1).get_by_role("checkbox")).to_have_attribute("aria-checked", "true")
    expect(cards.nth(0)).to_contain_text("[TEST] 1번 사진의 원래 활동")
    page.get_by_role("button", name="1개 활동 확정", exact=True).click()
    page.reload()
    page.get_by_text("[TEST] 둘째 사진만 고친 글", exact=True).wait_for()
    saved = page.evaluate("Object.entries(localStorage).filter(([k]) => k.startsWith('yuchion.compose.')).map(([,v]) => JSON.parse(v))")
    assert saved[0]["activityItems"][0]["candidate_id"] == generations[0][1]["candidate_id"]
    page.get_by_role("button", name="이전", exact=True).click()
    page.get_by_role("button", name="사진 속 활동 찾기", exact=True).click()
    expect(cards.nth(0).get_by_role("checkbox")).to_have_attribute("aria-checked", "false")
    expect(cards.nth(1).get_by_role("checkbox")).to_have_attribute("aria-checked", "false")
    expect(cards.nth(1)).to_contain_text("[TEST] 2번 사진의 원래 활동")
    saved = page.evaluate("Object.entries(localStorage).filter(([k]) => k.startsWith('yuchion.compose.')).map(([,v]) => JSON.parse(v))")
    assert saved[0]["activityItems"][0]["text"] == "[TEST] 둘째 사진만 고친 글"
    cards.nth(1).get_by_role("checkbox").click()
    page.get_by_role("button", name="1개 활동 확정", exact=True).click()
    def draft(route):
        writes.append((route.request.method, route.request.url, route.request.post_data_json))
        route.fulfill(status=503, json={"error": {"code": "AI_UNAVAILABLE", "message": "[TEST] 전송 모양만 확인"}})
    page.route("**/api/v1/daily-notes/drafts", draft)
    page.get_by_role("button", name="아이별 초안 만들기", exact=True).click()
    page.get_by_text("[TEST] 전송 모양만 확인", exact=True).wait_for()
    item, = writes[-1][2]["activity_items"]
    assert item["text"] == "[TEST] 2번 사진의 원래 활동"
    assert "candidate_id" not in item and "check_note" not in item
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
