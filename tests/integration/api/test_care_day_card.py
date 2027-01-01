"""[TEST] 투약·하원은 보내기 전 카드에 할 날이 보이고 그 날로 접수해요. 보낸 뒤에도 고쳐요(폭 390·1280). AI는 가짜 계획만 내요."""

from tests.integration.api.parent_confirm import send_button

import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app.core.parent_ask import kst_today
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_buddy_after_send import ask, card, send
from tests.integration.api.test_buddy_ask import planner as planner
from tests.integration.api.test_buddy_ask import say
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour

FORM = "http://localhost/parent/buddy?type={}&form=1"


def day(n):
    return (kst_today() + timedelta(days=n)).isoformat()


@pytest.fixture
def form(tour, planner):
    """홈의 [부탁하기]처럼 종류를 먼저 고른 카드. sent에는 접수한 내용이, asked에는 날을 물은 글이 쌓여요."""
    page, seen = tour
    sent, asked = [], []
    page.on("request", lambda r: (sent if r.url.endswith("/requests") else asked if r.url.endswith("/parent/ask") else []).append(json.loads(r.post_data or "null"))
            if r.method == "POST" else None)

    def open_form(kind, text):
        page.goto(FORM.format(kind))
        card(page).get_by_label("선생님께 보낼 말").fill(text)
        return card(page)
    yield page, planner, open_form, sent, asked
    assert not seen["console"] and not seen["http"], seen


def press(box):
    send_button(box).click()


def test_a_day_in_the_text_is_shown_before_it_is_sent(form):
    """"1월 4일 개학날"이라 썼는데 오늘로 접수되던 것(u14). 바꾼 까닭을 보이고 한 번 더 눌러야 보내요."""
    page, planner, open_form, sent, asked = form
    planner.plans["개학날"] = ask("medication", date=day(5))
    box = open_form("medication", "[TEST] 개학날 콧물약 5ml 먹여 주세요")
    assert box.get_by_role("button", name="오늘(").get_attribute("aria-pressed") == "true"
    press(box)
    box.get_by_text("글을 읽고 날짜를").wait_for()
    assert not sent and asked[-1]["chosen_type"] == "medication"
    send(page)
    assert sent[-1]["care_date"] == day(5) and len(asked) == 1


def test_no_day_in_the_text_goes_as_today_with_one_press(form):
    """읽은 뒤 날짜·칸이 그대로면 추가 확인 없이 보이던 오늘 날짜로 보낸다."""
    page, planner, open_form, sent, asked = form
    planner.plans["콧물약"] = ask("medication")
    open_form("medication", "[TEST] 콧물약 5ml 먹여 주세요")
    send(page)
    assert sent[-1]["care_date"] == day(0) and len(asked) == 1


@pytest.mark.parametrize("why", ["못 정함", "AI 못 씀"])
def test_an_unknown_day_is_asked_and_the_hand_picked_day_is_kept(form, why):
    page, planner, open_form, sent, asked = form
    if why == "못 정함":
        planner.plans["조만간"] = ask("pickup", date_unclear=True)
    box = open_form("pickup", "[TEST] 조만간 할머니가 23시 50분에 가요")
    press(box)
    box.get_by_text("날짜를 골라 주세요.").wait_for()
    assert not sent and box.get_by_text("언제 할 일인가요?").count() == 1
    box.get_by_role("button", name="다른 날").click()
    box.get_by_label("달력에서 날짜 고르기").fill(day(40))
    box.get_by_text("오늘부터 31일 뒤까지 고를 수 있어요.").wait_for()
    box.get_by_label("달력에서 날짜 고르기").fill(day(6))
    box.get_by_label("선생님께 보낼 말").fill("[TEST] 조만간 할머니가 23시 50분에 가세요")  # 글을 고쳐도 직접 고른 날은 그대로예요
    asked.clear()
    if why == "AI 못 씀":
        press(box)
        box.get_by_text("글을 읽지 못했어요. 날짜와 칸이 맞는지 확인하고 보내 주세요.", exact=True).wait_for()
        assert not sent  # 고른 날짜는 지키되 읽기 실패를 확인받기 전에는 보내지 않는다.
    send(page)
    assert sent[-1]["care_date"] == day(6)
    assert len(asked) == 1 and asked[0]["chosen_type"] == "pickup"  # 날짜 선택과 별개로 고친 글의 인계자는 읽어요.


def test_several_days_open_as_days_to_drop(form):
    page, planner, open_form, sent, _ = form
    planner.plans["사흘"] = ask("medication", days={"from": day(0), "count": 9})
    box = open_form("medication", "[TEST] 오늘부터 사흘 감기약 먹여 주세요")
    press(box)
    chips = box.get_by_role("group", name="전할 날짜").get_by_role("button")
    chips.first.wait_for()
    days = chips.count()
    chips.nth(1).click()
    send(page)
    assert len(sent[-1]["care_dates"]) == days - 1 >= 2


def test_the_day_is_changed_after_sending_and_a_cancelled_request_stops_there(form, client, parent):
    """보낸 뒤 '고칠래요'에도 날짜가 있어요. 취소한 요청은 '완료'까지 간 모양이 아니라 취소한 단계에서 멈춰요."""
    page, _, _, _, _ = form
    made = client.post(f"{BASE}/requests", headers=parent, json={"client_request_id": f"care-day-{page.viewport_size['width']}", "type": "medication",
                       "body": "[TEST] 콧물약", "child_id": str(seed.CHILD), "care_date": day(0)}).json()["request"]["id"]
    page.goto(f"http://localhost/parent/requests/{made}")
    for pick in (day(1), day(4)):
        page.get_by_role("button", name="고칠래요").click()
        page.get_by_role("button", name="날짜", exact=True).click()
        if pick == day(1):
            page.get_by_role("button", name="내일(").click()
        else:
            page.get_by_role("button", name="다른 날").click()
            page.get_by_label("달력에서 날짜 고르기").fill(pick)
            page.get_by_role("button", name="로 바꾸기").click()
        page.get_by_role("button", name="더 고칠 게 있어요").click()
        assert client.get(f"{BASE}/requests/{made}", headers=parent).json()["care"]["care_date"] == pick
    page.get_by_role("button", name="취소할래요").click()
    page.get_by_role("button", name="취소할게요").click()
    page.get_by_text("요청을 취소했다고 선생님께 알렸어요.").wait_for()
    steps = page.get_by_role("list", name="진행 단계").get_by_role("listitem")
    assert "취소" in steps.first.inner_text() and steps.last.inner_text().strip() == "완료", steps.all_inner_texts()


def test_director_sees_who_ended_a_request(tour, client, parent):
    """원장 '귀가·투약'의 끝남에서 보호자가 취소한 것은 처리한 것이 아니라고 보여요(u14d)."""
    page, _ = tour
    made = client.post(f"{BASE}/requests", headers=parent, json={"client_request_id": f"care-end-{page.viewport_size['width']}", "type": "medication",
                       "body": "[TEST] 취소할 약", "child_id": str(seed.CHILD), "care_date": day(5)}).json()["request"]["id"]
    assert client.post(f"{BASE}/requests/{made}/cancel", headers=parent).status_code == 200
    page.goto("http://localhost/director/care")
    page.get_by_role("tab", name="투약").click()
    page.get_by_role("button", name="끝남").click()
    assert "보호자가 취소했어요" in page.locator(f"#care-request-{made}").inner_text()


# 공휴일에 돌리면 화면은 방학보다 공휴일 이름을 먼저 보여 줘요
WHY = dict(re.findall(r'"(\d\d-\d\d)": "([^"]+)"', (Path(__file__).resolve().parents[3] / "apps/web/src/domain/closedDay.ts").read_text(encoding="utf-8"))).get(day(0)[5:], "겨울방학")
CLOSED = {"items": [dict(date=day(0), end_date=day(1), title="겨울방학", closed=True, kind="period")], "closed_days": [day(0), day(1)], "checking": []}


def guardians(page, *people):
    """등록된 보호자 (이름, 관계). 이름만으로는 누구인지 모르는 '라온 보호자' 같은 계정이에요."""
    rows = [dict(id=f"00000000-0000-4000-8000-{n:012d}", display_name=name, relation=relation) for n, (name, relation) in enumerate(people, 1)]
    page.route("**/pickup-guardians", lambda r: r.fulfill(json={"items": rows}))
    page.route("**/api/v1/requests", lambda r: r.fulfill(status=422, json={"error": {"code": "VALIDATION_FAILED"}}) if r.request.method == "POST" else r.fallback())
    return rows


def who(box):
    return [box.get_by_label(name, exact=True).input_value() for name in ("오는 분", "관계")]


@pytest.fixture
def pickup(tour, planner):
    """묻고 전하기로 연 하원 카드. 접수는 막고 보내려던 내용만 봐요."""
    page, _ = tour
    sent = []
    page.on("request", lambda r: sent.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/v1/requests") else None)

    def open_card(relation, *people):
        rows = guardians(page, *people)
        planner.plans["픽업"] = ask("pickup", date=day(1), care={"pickup_relation": relation} if relation else {})
        page.goto("http://localhost/parent/buddy")
        say(page, f"[TEST] 내일 {relation or ''} 픽업 부탁드려용")
        return card(page), rows
    return page, open_card, sent


def tap(box, group, name):
    box.get_by_role("group", name=group).get_by_role("button", name=name, exact=True).click()


@pytest.mark.parametrize("answer", ["엄마", "라온 보호자 · 아빠"])
def test_who_comes_is_asked_when_the_text_and_the_picked_guardian_differ(pickup, answer):
    """아빠 계정이 "엄마 픽업"이라 쓰고 '라온 보호자'를 누르면 카드에는 엄마로 보이는데 아빠로 저장되던 것(QA 14·02·11)."""
    page, open_card, sent = pickup
    box, rows = open_card("엄마", ("라온 보호자", "father"))
    tap(box, "오는 분 고르기", "라온 보호자 · 아빠")
    box.get_by_text("라온 보호자님은 아빠로 등록돼 있어요. 누가 오시나요?").wait_for()
    press(box)
    box.get_by_text("누가 오시는지 골라 주세요.").wait_for()
    assert not sent
    tap(box, "누가 오시나요", answer)
    box.get_by_text("누가 오시나요?").wait_for(state="detached")
    assert who(box) == (["", "엄마"] if answer == "엄마" else ["라온 보호자", "아빠"])
    press(box)
    box.get_by_text("맞지 않는 칸이 있어요").wait_for()
    assert sent[-1]["pickup_relation"] == who(box)[1]
    assert sent[-1].get("pickup_guardian_id") == (None if answer == "엄마" else rows[0]["id"])


def test_the_named_relation_picks_the_registered_guardian_of_that_relation(pickup):
    """엄마도 등록돼 있으면 '엄마'라고 답할 때 등록된 엄마로 보내요."""
    page, open_card, sent = pickup
    box, rows = open_card("엄마", ("라온 보호자", "father"), ("김봄", "mother"))
    tap(box, "오는 분 고르기", "라온 보호자 · 아빠")
    tap(box, "누가 오시나요", "김봄 · 엄마")
    press(box)
    box.get_by_text("맞지 않는 칸이 있어요").wait_for()
    assert who(box) == ["김봄", "엄마"] and sent[-1]["pickup_guardian_id"] == rows[1]["id"]


def test_relation_follows_the_picked_guardian_and_leaves_with_them(pickup):
    """고르면 등록된 관계가 보이고, 다른 관계를 누르면 묻고, 다른 사람을 적으면 앞사람의 관계가 남지 않아요."""
    page, open_card, _ = pickup
    box, _ = open_card(None, ("라온 보호자", "father"), ("김봄", "mother"))
    tap(box, "오는 분 고르기", "라온 보호자 · 아빠")
    assert who(box) == ["라온 보호자", "아빠"]
    tap(box, "오는 분 고르기", "김봄 · 엄마")
    assert who(box) == ["김봄", "엄마"]
    tap(box, "관계 고르기", "할머니")
    box.get_by_text("김봄님은 엄마로 등록돼 있어요. 누가 오시나요?").wait_for()
    tap(box, "누가 오시나요", "김봄 · 엄마")
    box.get_by_label("오는 분", exact=True).fill("박민수")
    assert who(box) == ["박민수", ""]
    tap(box, "오는 분 고르기", "김봄 · 엄마")
    tap(box, "오는 분 고르기", "김봄 · 엄마")
    assert who(box) == ["", ""]


def test_a_chosen_form_reads_who_comes_before_it_is_sent(form):
    """종류를 먼저 고른 카드는 보내기를 누를 때 글을 읽어요. 그때 다른 사람으로 읽히면 보내지 않고 물어요."""
    page, planner, open_form, sent, _ = form
    guardians(page, ("라온 보호자", "father"))
    planner.plans["픽업"] = ask("pickup", care={"pickup_relation": "엄마"})
    box = open_form("pickup", "[TEST] 엄마 픽업 부탁드려용")
    tap(box, "오는 분 고르기", "라온 보호자 · 아빠")
    press(box)
    box.get_by_text("라온 보호자님은 아빠로 등록돼 있어요. 누가 오시나요?").wait_for()
    # 카드에는 보호자가 고른 분을 그대로 두고, 글의 엄마와 고른 아빠를 나란히 물어요
    assert not sent and who(box) == ["라온 보호자", "아빠"]
    choices = box.get_by_role("group", name="누가 오시나요").get_by_role("button")
    assert choices.all_inner_texts() == ["엄마", "라온 보호자 · 아빠"]
    press(box)
    box.get_by_text("누가 오시는지 골라 주세요.").wait_for()
    assert not sent, "답하지 않고 다시 눌러도 보내지 않아요"


def test_everything_to_ask_comes_at_once(form):
    """방학 날 아빠 계정으로 "1/5 엄마 픽업"이라 쓰고 등록된 아빠를 눌러도 되묻는 것은 한 번이에요. 보내기는 두 번이면 가요."""
    page, planner, open_form, sent, _ = form
    guardians(page, ("라온 보호자", "father"))
    page.route("**/api/v1/calendar?*", lambda r: r.fulfill(json=CLOSED))
    planner.plans["픽업"] = ask("pickup", date=day(4), care={"pickup_relation": "엄마"})
    box = open_form("pickup", "[TEST] 엄마 픽업 부탁드려용")
    box.get_by_text(f"원이 쉬는 날이에요({WHY})").wait_for()
    tap(box, "오는 분 고르기", "라온 보호자 · 아빠")
    press(box)
    told = box.get_by_role("alert")
    told.get_by_text("글을 읽고 날짜를").wait_for()
    assert "누가 오시는지 골라 주세요." in told.inner_text() and not sent
    tap(box, "누가 오시나요", "엄마")
    assert "글을 읽고 날짜를" in told.inner_text() and "누가" not in told.inner_text()
    page.unroute("**/api/v1/requests")
    send(page)
    assert (sent[-1]["care_date"], sent[-1]["pickup_relation"]) == (day(4), "엄마") and "pickup_guardian_id" not in sent[-1]


def test_a_chosen_form_shows_the_day_and_the_person_it_read(form):
    """"1월 5일 할머니 김복순이 오십니다"가 오늘 날짜에 빈 이름으로 보이던 것(QA 14). 날이 바뀌어 다시 보일 때 사람도 같이 보여요."""
    page, planner, open_form, sent, _ = form
    planner.plans["김복순"] = ask("pickup", date=day(6), care={"pickup_name": "김복순", "pickup_relation": "할머니"})
    box = open_form("pickup", "[TEST] 다음 주 오후 3시 30분 할머니 김복순이 오십니다")
    press(box)
    box.get_by_text("글을 읽고 날짜를").wait_for()
    assert who(box) == ["김복순", "할머니"]
    send(page)
    assert (sent[-1]["care_date"], sent[-1]["pickup_name"], sent[-1]["pickup_relation"], sent[-1]["pickup_time"]) == (day(6), "김복순", "할머니", "15:30")


def test_a_closed_day_is_told_before_it_is_sent(form):
    """방학 날에 바로 보내도 쉬는 날이라는 말이 없던 것(QA 11). 방학에도 오는 아이가 있어 막지는 않아요."""
    page, planner, open_form, sent, _ = form
    planner.plans["콧물약"] = ask("medication")  # 휴원 안내를 검사하므로 재읽기는 성공·동일 값으로 둔다.
    page.route("**/api/v1/calendar?*", lambda r: r.fulfill(json=CLOSED))
    box = open_form("medication", "[TEST] 콧물약 5ml 먹여 주세요")
    box.get_by_text(f"원이 쉬는 날이에요({WHY}). 등원하는 날이 맞는지 봐 주세요.").wait_for()
    box.get_by_role("button", name="다른 날").click()
    box.get_by_label("달력에서 날짜 고르기").fill(day(4))
    box.get_by_text("원이 쉬는 날이에요").wait_for(state="detached")
    send(page)
    assert sent[-1]["care_date"] == day(4)
