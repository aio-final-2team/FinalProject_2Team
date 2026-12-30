"""[TEST] 선생님께 전한 뒤에도 유치온 친구가 먼저 듣고, 여러 날 부탁은 날마다 접수해요(폭 390·1280). AI는 가짜 계획만 내요."""

from tests.integration.api.parent_confirm import send_button, submit_payload

import json

import pytest

from app.core.parent_ask import kst_today
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_buddy_ask import planner as planner, say
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour

URL = "http://localhost/parent/buddy"
NONE = {"look": [], "send": None, "risk_level": "normal"}


def ask(kind, **more):
    return {"look": [], "send": {"type": kind, "date": None, **more}, "risk_level": "normal"}


@pytest.fixture
def talk(tour, planner):
    """문의 하나를 전해 둔 대화. posts에는 서버로 보낸 글이 차례로 쌓여요."""
    page, seen = tour
    posts = []
    page.on("request", lambda r: posts.append((r.url.split("/api/v1/")[-1], json.loads(r.post_data or "null"))) if r.method == "POST" and "/api/v1/" in r.url and "telemetry" not in r.url else None)
    planner.plans["항생제"] = ask("inquiry")
    page.goto(URL)
    say(page, "[TEST] 항생제를 계속 먹여야 되는지 아시나요?")
    send(page)
    page.get_by_text("문의로 선생님께 전했어요").wait_for()
    posts.clear()
    yield page, planner, posts
    assert not [line for line in seen["console"] if "409" not in line], seen


def card(page):
    return page.get_by_role("region", name="보내기 전에 확인")


def send(page):
    send_button(card(page)).click()
    card(page).wait_for(state="detached")


def test_new_request_after_sending_gets_a_card_and_booked_days(talk):
    page, planner, posts = talk
    planner.plans["감기약"] = ask("medication", days={"from": kst_today().isoformat(), "count": 9}, care={"medication_name": "감기약"})
    say(page, "[TEST] 저희 아이 9일간 감기약좀 점심먹고 먹여주세요!")
    card(page).wait_for()
    assert [p for p, _ in posts] == ["parent/ask"], posts  # 확인 없이 접수하지 않아요
    assert posts[0][1]["just_sent"]["type"] == "inquiry"
    chips = card(page).get_by_role("group", name="전할 날짜").get_by_role("button")
    days = chips.count()
    assert days >= 3 and "쉬는 날이라 뺐어요" in card(page).inner_text()  # 9일이면 주말이 꼭 들어요
    chips.nth(1).click()
    assert chips.nth(1).get_attribute("aria-pressed") == "false"
    send(page)
    page.get_by_text("투약으로 선생님께 전했어요").wait_for()
    sent = next(body for path, body in posts if path == "requests")
    assert len(sent["care_dates"]) == days - 1 and "care_date" not in sent
    page.get_by_text("에도 같은 부탁을 따로 전했어요").wait_for()
    assert page.get_by_text("문의로 선생님께 전했어요").count() == 1  # 앞서 전한 문의도 위에 그대로 있어요
    assert page.locator("main").inner_text().count("9일간 감기약좀") == 1  # 같은 글을 두 번 그리지 않아요
    # 하루를 취소하면 남은 날을 그 자리에서 알려요
    page.get_by_text("투약 요청에서 바꿀 게 있나요?").wait_for()  # 여러 요청이 이어지면 단추만 보고는 어느 요청인지 몰라요
    page.get_by_role("button", name="취소할래요").click()
    page.get_by_text("투약 요청을 정말 취소할까요?").wait_for()
    page.get_by_role("button", name="취소할게요").click()
    page.get_by_text("부탁은 그대로 남아 있어요").wait_for()


def test_words_with_nothing_to_tell_are_answered_not_sent(talk):
    page, planner, posts = talk
    planner.plans["대답해"] = NONE
    say(page, "[TEST] 대답해")
    button = page.get_by_role("button", name="선생님께 그대로 전하기")
    button.wait_for()
    assert page.get_by_text("답이 오면 알림으로 알려 드릴게요").count()
    page.wait_for_timeout(600)
    shown, dock = button.bounding_box(), page.locator(".dock").bounding_box()
    assert shown["y"] + shown["height"] <= dock["y"], "답이 입력칸에 가려요"
    assert [p for p, _ in posts] == ["parent/ask"] and not card(page).count()
    button.click()
    card(page).wait_for()
    assert not card(page).get_by_role("group", name="요청 종류").count()
    assert card(page).get_by_label("선생님께 보낼 말").input_value() == "[TEST] 대답해"
    assert [p for p, _ in posts] == ["parent/ask"], "전할 것 없는 말은 요청을 자동 접수하지 않아요"
    # 보내지 않은 카드가 열려 있으면 그 카드를 지우지 않아요
    say(page, "[TEST] 대답해 좀")
    page.get_by_text("아직 보내지 않은 글이 있어요").wait_for()
    assert card(page).count() == 1 and "just_sent" not in posts[-1][1]
    assert [p for p, _ in posts] == ["parent/ask", "parent/ask"], "답만 하고 자동으로 접수하거나 덧붙이지 않아요"


@pytest.mark.parametrize("risk", ["normal", "urgent"])
def test_added_words_join_the_request_just_sent(talk, risk):
    page, planner, posts = talk
    planner.plans["병원에서"] = {**NONE, "adds_to_sent": True, "risk_level": risk}
    say(page, "[TEST] 아, 병원에서 5일 먹으라고 했어요")
    page.get_by_text("선생님께 덧붙여 전했어요").wait_for()
    assert posts[-1][0].endswith("/messages") and posts[-1][1] == {"body": "[TEST] 아, 병원에서 5일 먹으라고 했어요", "all_days": True}
    page.wait_for_timeout(500)
    assert page.locator("main").inner_text().count("5일 먹으라고") == 1 and not card(page).count()


def test_no_answer_from_the_ai_lets_the_parent_choose(talk):
    page, _, posts = talk
    say(page, "[TEST] 콧물이 조금 나요")
    card(page).wait_for()
    assert [p for p, _ in posts] == ["parent/ask"]
    payload=submit_payload(page)
    assert payload["type"] == "inquiry" and payload["body"] == "[TEST] 콧물이 조금 나요"


def test_words_for_a_finished_request_open_a_new_card(talk):
    page, planner, posts = talk
    planner.plans["그리고"] = {**NONE, "adds_to_sent": True}
    page.route("**/messages", lambda r: r.fulfill(status=409, json={"error": {"code": "INVALID_TRANSITION", "message": "[TEST]"}}))
    say(page, "[TEST] 그리고 어제도 먹였어요")
    card(page).wait_for()
    page.get_by_text("이어서 새로 전할까요").wait_for()
    payload=submit_payload(page)
    assert payload["type"] == "inquiry" and payload["body"] == "[TEST] 그리고 어제도 먹였어요"


def test_editing_a_sent_time_uses_the_one_input(tour, planner):
    """전한 하원의 시간을 고치는 동안에는 그 칸만 받고, 끝나면 다시 유치온 친구가 들어요."""
    page, _ = tour
    planner.plans["데리러"] = ask("pickup", care={"pickup_relation": "이모"})
    page.goto(URL)
    say(page, "[TEST] 이모가 23시 50분에 데리러 가요")
    send(page)
    page.get_by_role("button", name="고칠래요").click()
    page.get_by_role("button", name="오는 시간", exact=True).click()
    box = page.get_by_label("오는 시간 고치기")
    box.fill("23:55")
    assert not page.get_by_label("유치온 친구에게 말하기").count()
    box.press("Enter")
    page.get_by_text("고쳐서 선생님께 다시 전했어요").wait_for()
    page.get_by_label("유치온 친구에게 말하기").wait_for()
    assert not box.count()


@pytest.mark.parametrize("way", ["restart", "switch"])
def test_leaving_an_edit_midway_gives_the_input_back(tour, planner, client, way):
    """고치는 중에 새로 시작하거나 그만두고 아이를 바꾸면, 다음 글은 약·시간 칸이 아니라 유치온 친구가 들어요."""
    page, _ = tour
    token = client.post(f"{BASE}/auth/login", json={"login_id": "parent01", "password": seed.DEMO_PASSWORD}).json()["access_token"]
    me = client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {token}"}).json()
    second = dict(me["children"][0], id="6a2e8de4-0869-4bff-85e2-bd61d036d18c", display_name="둘째")
    page.route("**/api/v1/me", lambda r: r.fulfill(json=dict(me, children=[*me["children"], second])))
    calls = []
    page.on("request", lambda r: calls.append((r.method, r.url.split("/api/v1/")[-1])) if r.method in ("PATCH", "POST") else None)
    planner.plans["데리러"] = ask("pickup", care={"pickup_relation": "이모"})
    page.goto(URL)
    say(page, "[TEST] 이모가 23시 50분에 데리러 가요")
    send(page)
    page.get_by_role("button", name="고칠래요").click()
    page.get_by_role("button", name="오는 시간", exact=True).click()
    page.get_by_label("오는 시간 고치기").fill("23:5")
    assert page.get_by_text("하원으로 선생님께 전했어요").count()
    if way == "restart":
        page.get_by_role("button", name="다른 내용 새로 말하기").click()
    else:
        page.get_by_role("button", name="그만둘래요").click()
        page.get_by_role("button", name="둘째", exact=True).click()
    box = page.get_by_label("유치온 친구에게 말하기")
    box.wait_for()
    assert box.input_value() == "" and not page.get_by_label("오는 시간 고치기").count()
    assert not page.get_by_text("하원으로 선생님께 전했어요").count()
    calls.clear()
    say(page, "[TEST] 우유 알레르기가 있어요")
    card(page).wait_for()
    assert [c for c in calls if "telemetry" not in c[1]] == [("POST", "parent/ask")]


def test_request_page_tells_what_was_taken_out_of_the_text(tour, client, parent):
    """요청 탭: 글에 섞인 투약을 서버가 따로 접수했으면 그 글 아래에 날짜와 링크로 알려요."""
    page, _ = tour
    made = client.post(f"{BASE}/requests", headers=parent, json={"client_request_id": "test-linked-01", "type": "inquiry",
                       "body": "[TEST] 궁금한 게 있어요. 감기약도 먹여 주세요", "child_id": str(seed.CHILD)}).json()["request"]["id"]
    detail = client.get(f"{BASE}/requests/{made}", headers=parent).json()
    other = "00000000-0000-4000-8000-0000000000d1"
    detail["linked"] = [dict(id=other, type="medication", status="received", care_date="2026-12-30", why="split", message_id=detail["messages"][0]["id"])]
    page.route(f"**/api/v1/requests/{made}", lambda r: r.fulfill(json=detail))
    page.goto(f"http://localhost/parent/requests/{made}")
    page.get_by_text("글에 있는 투약 부탁은 12월 30일 (수) 하루로 따로 접수했어요").wait_for()
    assert page.get_by_role("link", name="투약 요청 보기").get_attribute("href") == f"/parent/requests/{other}"
