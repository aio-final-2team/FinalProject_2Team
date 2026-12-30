"""[TEST] 상담을 잡은 뒤 보호자가 이어 쓴 글: 담임이 답하거나 답장 없이 마무리하고, 잡은 상담은 그대로 보여요."""

import pytest

from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_qa24_talk_screens import card, thread as thread

WHY = "상담 시간을 정한 뒤 보호자가 이어 쓴 글이에요."


@pytest.fixture
def wrote(thread):
    data = card(check_result={"passed": False, "attempt": 0, "issues": [{"field": "출처", "problem": WHY}]})
    data["request"].update(type="consultation", status="sent_or_booked")
    data["messages"][0]["body"] = "[TEST] 네 감사합니다"
    page, sent = thread(data), []
    page.route("**/cards/*/decisions", lambda r: (sent.append(r.request.post_data_json), r.fulfill(json={}))[-1])
    page.get_by_text(WHY).wait_for()
    return page, sent


def test_teacher_answers_what_the_parent_wrote_after_booking(wrote):
    page, sent = wrote
    page.get_by_label("답장 내용").fill("[TEST] 그날 뵐게요.")
    page.get_by_role("button", name="보내기").click()
    page.get_by_text("보호자에게 보냈어요").wait_for()
    assert sent == [dict(version=1, decision="edit_approve", edited_content=dict(text="[TEST] 그날 뵐게요."))]


def test_teacher_closes_it_without_an_answer(wrote):
    page, sent = wrote
    page.get_by_role("button", name="더 보기").click()
    assert not page.get_by_text("상담 거절").count() and not page.get_by_text("보류", exact=True).count()
    page.get_by_text("답장 없이 마무리").click()
    page.get_by_text("마무리했어요").wait_for()
    assert sent == [dict(version=1, decision="complete")]
