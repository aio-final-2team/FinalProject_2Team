"""[TEST] 검토의 맥락과 후속 요청 우선 버튼을 모바일·PC에서 확인해요."""
import pytest
from tests.integration.api.test_mt_rvw_inbox import review, scene as scene
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.mark.parametrize("width", [390, 1280])
def test_cardless_context(scene, width):
    page, start, reviews, *_ = scene
    page.set_viewport_size({"width": width, "height": 844})
    row = review(card=None, reason="검토해 주세요")
    row.update(child_name="하늘", request_preview="상담 시간을 부탁드려요", allowed_actions=["confirm", "recheck", "create_followup"])
    reviews.append(row)
    start("teacher", f"/teacher/home?review={row['id']}")
    detail = page.get_by_role("dialog", name="선생님 확인")
    assert detail.get_by_role("heading").inner_text() == "하늘 · 상담 시간"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_event_report_explains_conflicts_and_links_materials(scene):
    page, start, reviews, *_ = scene
    row = review(card=None, reason="H1 · 일정 확인")
    row.update(kind="director_report", event_check=dict(document_id="test", document_title="겨울 행사 통신문",
        conflicts=[dict(kind="weekday", date="2026-12-25", written="목", weekday="금"),
                   dict(kind="date", dates=["2026-12-25", "2026-12-26"])]))
    row["target"].update(work_type="event_check", source_kind="event_check")
    reviews.append(row)
    start("director")
    detail = page.get_by_role("article")
    assert detail.get_by_role("heading").inner_text() == "겨울 행사 통신문"
    assert detail.get_by_text("2026-12-25: 통신문에는 목요일, 실제는 금요일이에요.", exact=True).is_visible()
    assert detail.get_by_text("일정 자료의 날짜가 달라요: 2026-12-25 · 2026-12-26", exact=True).is_visible()
    assert detail.get_by_role("link", name="원 자료에서 확인하기").get_attribute("href") == "/director/overview"


@pytest.mark.parametrize("width", [390, 1280])
def test_followup_is_primary_before_confirm(scene, width):
    page, start, reviews, *_ = scene
    page.set_viewport_size({"width": width, "height": 844})
    row = review(card=None, reason="검토해 주세요")
    row["allowed_actions"] = ["confirm", "recheck", "create_followup"]
    reviews.append(row)
    start("teacher", f"/teacher/home?review={row['id']}")
    detail = page.get_by_role("dialog", name="선생님 확인")
    detail.wait_for()
    buttons = detail.get_by_role("button")
    assert buttons.all_text_contents() == ["후속 요청 만들기", "확인하고 계속", "AI에게 다시 점검 요청"]
    assert "pri" in buttons.first.get_attribute("class")
    assert detail.get_by_text("확인만 하면 후속 요청을 만들 수 없어요.", exact=True).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
