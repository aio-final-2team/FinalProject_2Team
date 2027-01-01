"""[TEST] 답장과 함께 나갈 근거를 보내기 전에 보고 빼는 화면."""

import pytest

from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_parent_tour import tour as tour
from tests.integration.api.test_qa24_talk_screens import CARD, card, thread as thread

DRAFT = "[TEST] 내일은 물통과 여벌옷을 챙겨 주세요."


def _source(chunk, title, visible=True, **over):
    return dict(dict(document_title=title, location="둘째 쪽 준비물 안내", effective_from="2027-01-02", quote="물통, 여벌옷", is_current=True,
                     source_kind="document", chunk_id=chunk, parent_visible=visible), **over)


@pytest.fixture
def reply(thread):
    data = card(draft={"text": DRAFT}, check_result={"passed": True, "issues": []})
    data["evidence"] = [_source(11, "1월 가정통신문"), _source(12, "겨울 놀이 한마당 안내와 준비물 목록"),
                        _source(13, "교직원 회의록", False)]
    sent = []
    page = thread(data)
    page.route("**/cards/*/decisions", lambda r: (sent.append(r.request.post_data_json), r.fulfill(json={}))[-1])
    page.get_by_text("함께 보낼 근거 2개").wait_for()
    return page, sent


def test_teacher_takes_out_a_source_and_it_stays_out_after_coming_back(reply):
    page, sent = reply
    page.get_by_text("함께 보낼 근거 2개").click()
    picks = page.locator(".ev-pick")
    assert not picks.get_by_text("교직원 회의록").count()
    picks.get_by_role("button", name="겨울 놀이 한마당").click()
    page.get_by_text("함께 보낼 근거 1개").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto(f"http://localhost/teacher/inbox/{CARD}")
    page.get_by_text("함께 보낼 근거 1개").wait_for()
    page.get_by_role("button", name="보내기").click()
    page.get_by_text("보호자에게 보냈어요").wait_for()
    assert sent == [dict(version=1, decision="edit_approve", edited_content=dict(text=DRAFT, evidence_chunk_ids=[11]))]


def test_sending_as_is_does_not_count_as_an_edit(reply):
    page, sent = reply
    page.get_by_role("button", name="보내기").click()
    page.get_by_text("보호자에게 보냈어요").wait_for()
    assert sent == [dict(version=1, decision="approve")]


def test_rewriting_from_an_empty_box_leaves_the_old_sources_behind(reply):
    page, sent = reply
    box = page.get_by_label("답장 내용")
    box.fill("")
    page.get_by_text("함께 보낼 근거 0개 · 답장만 보내요").wait_for()
    box.fill("[TEST] 내일 전화드릴게요.")
    page.get_by_role("button", name="보내기").click()
    page.get_by_text("보호자에게 보냈어요").wait_for()
    assert sent == [dict(version=1, decision="edit_approve", edited_content=dict(text="[TEST] 내일 전화드릴게요.", evidence_chunk_ids=[]))]
