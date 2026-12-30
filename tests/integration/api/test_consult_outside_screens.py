"""[TEST] 저녁이나 주말에만 되는 보호자의 상담 화면: 까닭, 선생님께 여쭤보기, 다시 들어와도 남는 것, 담임이 보는 카드. 폭 390과 1280."""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests.integration.api.test_consultations import consultation_backend as consultation_backend, prepare
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_parent_tour import tour as tour
from tests.integration.api.test_qa24_talk_screens import card, thread as thread

SHOTS = Path(__file__).resolve().parents[3] / "shots"
AT = datetime.now(timezone(timedelta(hours=9))).replace(microsecond=0)
OUTSIDE = dict(outside_hours=True, off_wish=True, requested_mode="video", open_hours=dict(opens="09:00", closes="18:00"))
NOTHING = "선생님이 더 알고 싶은 게 있어요"


def shot(page, name):
    SHOTS.mkdir(exist_ok=True)
    page.wait_for_timeout(300)
    page.screenshot(path=SHOTS / f"{name}_{page.viewport_size['width']}.png")


@pytest.fixture
def talk(tour, client, parent, teacher, consultation_backend):
    """진짜 상세 응답에 상담 칸만 바꿔 넣어요. 바꾼 값은 다음에 읽을 때부터 보여요."""
    page, seen = tour
    rid, _, _ = prepare(client, parent, teacher)
    state, posts = dict(consultation=dict(OUTSIDE), status=None, messages=[]), []

    def detail(route):
        view = client.get(f"/api/v1/requests/{rid}", headers=parent).json()
        view["consultation"].update(state["consultation"])
        view["request"].update({k: state[k] for k in ("status", "status_label") if state.get(k)})
        view["messages"] += state["messages"]
        route.fulfill(json=view)

    def choices(route):
        posts.append(route.request.post_data_json)
        state.update(status="awaiting_review", status_label="선생님이 확인하고 있어요")
        state["consultation"].update(slots=[], asked_teacher=True)
        route.fulfill(json=dict(slots=[], request=dict(id=rid, status="awaiting_review", parent_confirmed_at=None)))

    page.route(re.compile(rf"/api/v1/requests/{rid}$"), detail)
    page.route(re.compile(rf"/api/v1/requests/{rid}/slot-choices$"), choices)
    return page, f"http://localhost/parent/requests/{rid}", state, posts


def test_reason_and_two_ways_forward_then_ask_the_teacher(talk):
    page, url, _, posts = talk
    page.goto(url)
    page.get_by_text("원 상담은 평일 09:00부터 18:00까지예요.").wait_for()
    page.get_by_text("화상 상담으로 선생님께 전했어요.").wait_for()
    assert page.get_by_role("group", name="후보 시간").get_by_role("button").count() == 3
    assert not page.get_by_role("button", name="맞는 시간이 없어요").count() and not page.get_by_text(NOTHING).count()
    page.get_by_role("button", name="다른 때 적기").wait_for()
    shot(page, "1_시간_밖_첫_답")
    page.get_by_role("button", name="선생님께 여쭤보기").click()
    page.get_by_text("선생님께 여쭤봤어요.").wait_for()
    assert posts == [dict(none_fit=True, ask_teacher=True)]
    page.reload()
    page.get_by_text("선생님께 여쭤봤어요.").wait_for()
    shot(page, "2_여쭤본_뒤")


def test_words_being_written_go_along_and_stay(talk):
    page, url, state, posts = talk
    page.goto(url)
    page.get_by_role("button", name="다른 때 적기").click()
    page.get_by_label("원하는 때").fill("[TEST] 저녁 6시 반 이후만 돼요")
    shot(page, "3_다른_때_적기")
    state["consultation"]["wishes"] = [dict(text="[TEST] 저녁 6시 반 이후만 돼요", at=AT.isoformat())]
    page.get_by_role("button", name="선생님께 여쭤보기").click()
    page.get_by_text(f"오늘 {AT:%H:%M}에 알린 때: “[TEST] 저녁 6시 반 이후만 돼요”").wait_for()
    assert posts == [dict(none_fit=True, ask_teacher=True, preferred_times="[TEST] 저녁 6시 반 이후만 돼요")]


def test_a_question_is_shown_only_when_there_is_one(talk):
    page, url, state, _ = talk
    state["consultation"] = dict(slots=[], outside_hours=False, requested_mode=None, question="맞는 빈 시간을 찾지 못했어요. 다른 가능한 날짜를 알려 주세요.")
    page.goto(url)
    page.get_by_text("맞는 빈 시간을 찾지 못했어요. 다른 가능한 날짜를 알려 주세요.").wait_for()
    shot(page, "4_빈_시간_없음")
    state["consultation"] = dict(OUTSIDE, slots=[], question=None)
    state["status_label"] = "선생님 글을 확인해 주세요"
    state["messages"] = [dict(id=9001, sender_type="user", sender_role="teacher", created_at=AT.isoformat(),
                              body="[TEST] 저녁 화상은 어렵지만 수요일 19:00에 제가 전화드릴게요. 괜찮으세요?")]
    page.reload()
    page.get_by_text("수요일 19:00에 제가 전화드릴게요").wait_for()
    assert not page.get_by_text(NOTHING).count() and not page.get_by_text("찾지 못했어요").count()
    shot(page, "5_선생님이_답함")


def test_teacher_sees_what_is_wanted_and_what_the_app_cannot_do(thread):
    wanted = "보호자가 상담 시간(평일 09:00~18:00) 밖의 때를 바라세요. 바란 때: 19:00부터 · 화상"
    limit = "앱 예약과 화상 방은 원 상담 시간 안에서만 만들 수 있어요."
    data = card(draft={"text": "", "outside_hours": True}, check_result={"passed": False, "attempt": 0, "issues": [
        {"field": "상담 시간", "problem": problem} for problem in (wanted, limit)]})
    data["request"].update(type="consultation")
    data["messages"][0]["body"] = "[TEST] 요즘 친구랑 자꾸 다툰다고 해서요. 퇴근 후 저녁 7시쯤 화상으로도 가능할까요?"
    page = thread(data)
    page.get_by_text(wanted).wait_for()
    page.get_by_text(limit).wait_for()
    assert page.get_by_label("답장 내용").is_visible()
    shot(page, "6_담임_카드")
