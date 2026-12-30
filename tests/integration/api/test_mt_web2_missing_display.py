"""[TEST] 교사 마감·검토함·상담 준비 안내를 빌드한 웹에서 한 번에 확인한다."""

from tests.integration.api.test_daily_notes import batch
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

BODY = "[TEST] 블록으로 집을 지었어요."
PHOTO = "이 아이는 사진이 비어 있어요."


def assert_fits(page, tmp_path):
    fits = page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    shot = tmp_path / "overflow.png"
    if not fits:
        page.screenshot(path=str(shot), full_page=True)
    assert fits, (str(shot), page.evaluate("""() => {
      const panel = document.querySelector('[aria-label="알림장 빈 칸"]');
      const display = panel?.style.display;
      if (panel) panel.style.display = 'none';
      const withoutPanel = document.documentElement.scrollWidth;
      if (panel) panel.style.display = display;
      return {withoutPanel, width:innerWidth, overflow:[...document.querySelectorAll('body *')]
        .filter(el => !el.children.length && el.getBoundingClientRect().right > innerWidth)
        .map(el => ({tag:el.tagName, text:el.textContent.slice(0,80),
          right:el.getBoundingClientRect().right})).slice(0,20)};
    }"""))




# 검토함은 서버 사유 원문 대신 정해 둔 안내문만 보여 준다(원문·내부 값 비노출).
SHOWN_REASON = "선생님 확인이 필요해요"


def test_consultation_and_absent_fields(web):
    page, open_page, writes, _ = web
    page.set_default_timeout(15000)
    review = dict(id="prep", version=1, kind="director_report", reason="[TEST] 상담 준비",
                  allowed_actions=["confirm"], target={"work_type": "consult_prep", "source_kind": "consult_prep"},
                  missing_fields=["previous_record", "observation"])
    page.route("**/staff/reviews?*", lambda r: r.fulfill(json={"items": [review], "page": 1, "size": 100, "total": 1}))
    open_page("teacher", "/teacher/home?review=prep")
    panel = page.get_by_role("dialog", name="선생님 확인")
    panel.get_by_text(SHOWN_REASON, exact=True).wait_for()
    assert panel.get_by_text("이 아이는 이전 확정 기록·오늘 관찰이 비어 있어요.", exact=True).is_visible()
    assert panel.get_by_role("button").all_text_contents() == ["확인하고 계속"]
    del review["missing_fields"]
    page.reload()
    panel.get_by_text(SHOWN_REASON, exact=True).wait_for()
    assert "비어 있어요" not in panel.inner_text() and not page.get_by_text("빠진 칸 보기").count()
    assert not writes and review["reason"] not in str(writes)


def test_parent_home_never_renders_staff_fields(web):
    page, open_page, writes, _ = web
    child = {"id": "one", "display_name": "하늘", "classroom_id": "room"}
    page.route("**/api/v1/me", lambda r: r.fulfill(json={"children": [child]}))
    note = dict(id="sent", child_id="one", note_date=batch()["note_date"], status="sent",
                sent_at=batch()["note_date"] + "T16:00:00+09:00",
                content={"items": [dict(key="day", label="반 활동", value=BODY)]}, open_checks=[])
    page.route("**/daily-notes?*", lambda r: r.fulfill(json={
        "items": [note], "total": 1, "page": 1, "size": 100, "missing_fields": {"one": ["photo"]}}))
    open_page("parent", f"/parent/notes/{note['note_date']}")
    page.get_by_text(BODY, exact=True).wait_for()
    assert "비어 있어요" not in page.locator("body").inner_text()
    assert not page.get_by_role("region", name="알림장 빈 칸").count()
    assert not writes and BODY not in str(writes)
