"""[TEST] 상담을 잡은 뒤의 화면: 이어 쓴 글에 답하기, 누가 취소했는지, 어느 아이의 상담인지."""

import json
import os
import re
from datetime import datetime, timedelta, timezone

import pytest

from tests.integration.api.card_list_fixture import card_list

from app import backend
from app.mock import seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_parent_tour import tour as tour
from tests.integration.api.test_qa24_talk_screens import AT, CARD, card, thread as thread

WHY = "상담 시간을 정한 뒤 보호자가 이어 쓴 글이에요."


@pytest.fixture(params=["sent_or_booked", "needs_info"], ids=["booked", "choosing-again"])
def wrote(request, thread):
    data = card(after_booking=True, check_result={"passed": False, "attempt": 0, "issues": [{"field": "출처", "problem": WHY}]})
    data["request"].update(type="consultation", status=request.param)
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


def test_inbox_tells_an_answer_from_a_time_to_confirm(thread):
    page = thread(card())
    row = dict(version=1, status="pending", status_label="", child_id=str(seed.CHILD), child_name="하늘", request_type="consultation", is_urgent=False, inbox_filter="needs_review", teacher_tab="needs_review", home_tab=None, is_closed=False)
    rows = [dict(row, id=CARD, kind="reply_draft", home_tab="send", title="[TEST] 이어 쓴 글"), dict(row, id=CARD[:-1] + "9", kind="consult_slots", title="[TEST] 고른 시간")]
    page.route(re.compile(r"/api/v1/cards\?"), lambda r: r.fulfill(json=card_list(rows if "queue=teacher_now" in r.request.url else [],summary=dict(teacher_now=2),counts=dict(needs_review=2))))
    page.goto("http://localhost/teacher/inbox")
    page.get_by_text("답장 확인", exact=True).wait_for()
    assert page.get_by_text("답장 확인", exact=True).count() == page.get_by_text("시간 확정", exact=True).count() == 1


@pytest.fixture
def director(web, monkeypatch):
    monkeypatch.setattr(backend, "users", store)
    page, open_page, writes, _ = web

    def show(data):
        page.route(re.compile(rf"/api/v1/cards/{CARD}$"), lambda r: r.fulfill(json=data))
        open_page("director", f"/director/inbox/{CARD}")
        return page, writes

    return show


@pytest.mark.parametrize("by,who", [("teacher", "교직원"), ("parent", "학부모")])
def test_director_history_says_who_cancelled(director, by, who):
    data = card(kind="consult_slots", status="done", is_closed=True)
    data["request"].update(type="consultation", status="rejected")
    data["cancellations"] = [dict(rescheduled=True), dict(rescheduled=False)]
    data["timeline"] = [dict(id=i, action="cancelled", actor_type="user", agent_name=None, created_at=AT.format(i), card_id=None,
                             detail=dict(cancelled_by=by, rescheduled=again)) for i, again in enumerate((True, False))]
    page, _ = director(data)
    page.get_by_text("상담 취소됨", exact=True).wait_for()
    page.get_by_text("처리 기록").first.click()
    lines = [re.sub(r"\s+", " ", x) for x in page.locator("details ol li").all_inner_texts()]
    assert [line.split(" · ")[0] for line in lines] == [f"{who} 상담 시간 다시 잡기", f"{who} 상담 취소"]


def test_director_can_direct_an_urgent_letter_on_a_booked_consultation(director):
    data = card(kind="director_report", after_booking=True, is_urgent=True, draft={"text": "", "summary": "[TEST] 다쳤어요"})
    data["request"].update(type="consultation", status="sent_or_booked", risk_level="urgent")
    page, _ = director(data)
    sent = []
    page.route("**/cards/*/instructions", lambda r: (sent.append(r.request.post_data_json), r.fulfill(json={}))[-1])
    page.get_by_role("button", name="지시 남기기").click()
    page.get_by_role("dialog").get_by_role("textbox").fill("[TEST] 바로 전화해 주세요")
    page.get_by_role("dialog").get_by_role("button", name=re.compile("남기기")).click()
    page.wait_for_function("() => !document.querySelector('[role=dialog]')")
    assert sent == [dict(version=1, instruction="[TEST] 바로 전화해 주세요")]


@pytest.mark.parametrize("mode", ["in_person", "video"])
@pytest.mark.parametrize("kids", [1, 2])
def test_a_siblings_consultation_is_named_before_it_can_be_changed(tour, client, kids, mode):
    """노을을 골라도 바다의 예약이 노을 것처럼 보이지 않고, 바꾸거나 취소하는 창에는 아이 이름이 있어요."""
    page, _ = tour
    login = client.post(f"{BASE}/auth/login", json={"login_id": "parent01", "password": seed.DEMO_PASSWORD}).json()
    me = client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {login['access_token']}"}).json()
    sea = dict(me["children"][0], display_name="바다")
    dusk = dict(sea, id="6a2e8de4-0869-4bff-85e2-bd61d036d18c", display_name="노을")
    page.route("**/api/v1/me", lambda r: r.fulfill(json=dict(me, children=[sea, dusk][:kids])))
    page.add_init_script(f"sessionStorage.setItem('yuchion.p2.child', {json.dumps([sea, dusk][kids - 1]['id'])})")
    now = datetime.now(timezone(timedelta(hours=9)))
    start = now + timedelta(minutes=40)
    if start.date() != now.date():
        pytest.skip("[TEST] 자정 무렵에는 오늘 상담을 만들 수 없어요")
    rid = "11111111-2222-4333-8444-555555555558"
    item = dict(id=rid, type="consultation", title="[TEST] 바다 상담", status="sent_or_booked", status_label="예약 확정", next_action=None,
                missing_fields=[], child_id=sea["id"], child_name="바다", consult_start=start.isoformat(), created_at=now.isoformat(), updated_at=now.isoformat())
    booking = dict(id=rid[:-1] + "9", room="상담실", mode=mode, period=dict(start=start.isoformat(), end=(start + timedelta(minutes=30)).isoformat()))
    page.route(re.compile(r"/api/v1/requests(\?|$)"), lambda r: r.fulfill(json=dict(items=[item], total=1, page=1, size=100)))
    page.route(re.compile(rf"/api/v1/requests/{rid}$"), lambda r: r.fulfill(json=dict(
        request=item, messages=[], sources=[], timeline=[], care=None, rejection=None,
        consultation=dict(slots=[], booking=booking, cancellations=[]))))
    named = "바다 · " if kids == 2 else ""
    page.goto("http://localhost/parent/home")
    assert page.locator("section.now .when").inner_text().startswith(f"{named}{start:%H:%M} 상담")
    page.goto("http://localhost/parent/all")
    page.get_by_text("하원·투약 기록").wait_for()
    page.wait_for_load_state("networkidle")
    assert page.get_by_text("예약 있음").count() == (kids == 1)
    page.goto("http://localhost/parent/consultations")
    card_ = page.locator("a.ctoday")
    assert card_.locator(".ctoday-when").inner_text().startswith(f"{named}오늘")
    card_.click()
    page.get_by_role("button", name="시간 바꾸기·취소").wait_for()
    assert page.locator("header .sub").last.inner_text().startswith(named)
    page.get_by_role("button", name="시간 바꾸기·취소").click()
    assert page.get_by_role("dialog").get_by_role("heading").inner_text() == f"{named}오늘 {start:%H:%M} 상담"
    if os.path.isdir("shots"):  # 눈으로 볼 때만 폴더를 만들어 둬요
        page.screenshot(path=f"shots/sibling_{kids}_{mode}_{page.viewport_size['width']}.png")
