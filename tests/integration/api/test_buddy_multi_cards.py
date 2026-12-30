"""[TEST] 여러 부탁 카드와 열린 카드 고치기·조회·AI 실패 화면 시험 5개(폭 390·1280). AI는 가짜 계획만 내요."""

import json
from datetime import timedelta

from app.core.parent_ask import kst_today
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.parent_confirm import send_button
from tests.integration.api.test_buddy_ask import planner as planner, say
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour

URL = "http://localhost/parent/buddy"


def day(n):
    return (kst_today() + timedelta(days=n)).isoformat()


def cards(page):
    return page.get_by_role("region", name="보내기 전에 확인")


def track_posts(page):
    asks, reqs = [], []

    def on_req(r):
        if r.method != "POST":
            return
        if r.url.endswith("/api/v1/parent/ask"):
            asks.append(json.loads(r.post_data or "null"))
        elif r.url.endswith("/api/v1/requests"):
            reqs.append(json.loads(r.post_data or "null"))

    page.on("request", on_req)
    return asks, reqs


def test_multi_request_opens_two_cards_and_sends_two_requests(tour, planner):
    """① 약+하원 한 글 → 카드 2장, 각각 보내면 요청 2건."""
    page, seen = tour
    _, reqs = track_posts(page)
    tomorrow = day(1)
    planner.plans["콧물약"] = {
        "look": [],
        "send": [
            {
                "type": "medication",
                "quote": "내일 콧물약 3ml 먹여 주시고",
                "date": tomorrow,
                "care": {"medication_name": "콧물약", "medication_dose": "3ml"},
            },
            {
                "type": "pickup",
                "quote": "할머니가 16:00에 데리러 가요",
                "date": tomorrow,
                "care": {"pickup_relation": "할머니", "pickup_time": "16:00"},
            },
        ],
        "risk_level": "normal",
    }
    page.goto(URL)
    say(page, "[TEST] 내일 콧물약 3ml 먹여 주시고 할머니가 16:00에 데리러 가요")
    page.get_by_text("부탁을 하나씩 나눠 정리했어요. 확인하고 각각 보내 주세요.", exact=True).wait_for()
    assert cards(page).count() == 2

    send_button(cards(page).first).click()
    page.wait_for_function("() => document.querySelectorAll('[aria-label=\"보내기 전에 확인\"]').length === 1")
    assert len(reqs) == 1 and reqs[0]["type"] == "medication"
    assert reqs[0]["care_date"] == tomorrow and reqs[0]["medication_name"] == "콧물약" and reqs[0]["medication_dose"] == "3ml"

    send_button(cards(page).first).click()
    cards(page).wait_for(state="detached")
    assert len(reqs) == 2 and reqs[1]["type"] == "pickup"
    assert reqs[1]["care_date"] == tomorrow and reqs[1]["pickup_relation"] == "할머니" and reqs[1]["pickup_time"] == "16:00"
    assert not seen["console"] and not seen["http"], seen


def test_patch_medication_dose_keeps_name_time_and_date(tour, planner):
    """② 약 2ml로 고치기 → 이름·시간·날 유지."""
    page, seen = tour
    asks, reqs = track_posts(page)
    tomorrow = day(1)
    planner.plans["기침 시럽"] = {
        "look": [],
        "send": [
            {
                "type": "medication",
                "quote": "[TEST] 내일 점심 먹은 뒤 기침 시럽 3ml 먹여 주세요",
                "date": tomorrow,
                "care": {"medication_name": "기침 시럽", "medication_dose": "3ml", "medication_time": "점심 먹은 뒤"},
            }
        ],
        "risk_level": "normal",
    }
    planner.plans["2ml"] = {
        "look": [],
        "patches": [{"id": "0", "care": {"medication_dose": "2ml"}}],
        "send": [],
        "risk_level": "normal",
    }
    page.goto(URL)
    say(page, "[TEST] 내일 점심 먹은 뒤 기침 시럽 3ml 먹여 주세요")
    cards(page).wait_for()
    assert cards(page).get_by_label("양", exact=True).input_value() == "3ml"

    say(page, "[TEST] 양만 2ml로 바꿔 주세요")
    page.wait_for_function("() => document.querySelector('input[aria-label=\"양\"]')?.value === '2ml'")
    assert cards(page).get_by_label("약", exact=True).input_value() == "기침 시럽"
    assert cards(page).get_by_label("시간", exact=True).input_value() == "점심 먹은 뒤"
    assert asks[-1]["open_cards"][0]["dates"] == [tomorrow]
    assert asks[-1]["open_cards"][0]["care"]["medication_name"] == "기침 시럽"

    send_button(cards(page)).click()
    cards(page).wait_for(state="detached")
    assert len(reqs) == 1
    assert reqs[0]["care_date"] == tomorrow
    assert reqs[0]["medication_name"] == "기침 시럽"
    assert reqs[0]["medication_dose"] == "2ml"
    assert reqs[0]["medication_time"] == "점심 먹은 뒤"
    assert "\n" in reqs[0]["body"]
    assert not seen["console"] and not seen["http"], seen


def test_patch_pickup_time_keeps_person_and_date_with_1630(tour, planner, client, parent):
    """③ 하원 3시→4시 반 → 사람·날 유지, 칸이 16:30."""
    page, seen = tour
    asks, reqs = track_posts(page)
    tomorrow = day(1)
    guardian = client.get(f"{BASE}/children/{seed.CHILD}/pickup-guardians", headers=parent).json()["items"][0]
    rel_label = {"mother": "엄마", "father": "아빠", "grandparent": "조부모", "other": "그 밖의 보호자"}.get(
        guardian.get("relation"), guardian.get("relation") or ""
    )
    chip_label = f"{guardian['display_name']} · {rel_label}" if rel_label else guardian["display_name"]
    planner.plans["3시"] = {
        "look": [],
        "send": [
            {
                "type": "pickup",
                "quote": "[TEST] 내일 3시에 데리러 가요",
                "date": tomorrow,
                "care": {"pickup_time": "3시"},
            }
        ],
        "risk_level": "normal",
    }
    planner.plans["4시 반"] = {
        "look": [],
        "patches": [{"id": "0", "care": {"pickup_time": "4시 반"}}],
        "send": [],
        "risk_level": "normal",
    }
    page.goto(URL)
    say(page, "[TEST] 내일 3시에 데리러 가요")
    card = cards(page)
    card.wait_for()
    card.get_by_role("button", name=chip_label, exact=True).click()
    assert card.get_by_label("시간", exact=True).input_value() == "15:00"

    say(page, "[TEST] 4시 반으로 바꿔 주세요")
    page.wait_for_function("() => document.querySelector('input[aria-label=\"시간\"]')?.value === '16:30'")
    assert "pickup_guardian_id" not in asks[-1]["open_cards"][0].get("care", {})
    assert card.get_by_label("오는 분", exact=True).input_value() == guardian["display_name"]
    assert card.get_by_label("관계", exact=True).input_value() == rel_label
    assert card.get_by_role("button", name=chip_label, exact=True).get_attribute("aria-pressed") == "true"

    send_button(card).click()
    card.wait_for(state="detached")
    assert len(reqs) == 1
    assert reqs[0]["care_date"] == tomorrow
    assert reqs[0]["pickup_time"] == "16:30"
    assert reqs[0]["pickup_guardian_id"] == guardian["id"]
    assert not seen["console"] and not seen["http"], seen


def test_lookup_meal_while_card_open_keeps_card_and_typed_values(tour, planner):
    """④ 카드 연 채 식단 묻기 → 조회 답을 위에 넣고 카드와 직접 쓴 값 유지."""
    page, seen = tour
    today, tomorrow = day(0), day(1)
    planner.plans["기침 시럽"] = {
        "look": [],
        "send": [
            {
                "type": "medication",
                "quote": "[TEST] 내일 기침 시럽 먹여 주세요",
                "date": tomorrow,
                "care": {"medication_name": "기침 시럽"},
            }
        ],
        "risk_level": "normal",
    }
    planner.plans["식단"] = {
        "look": [{"what": "meal", "from": today, "to": today}],
        "patches": [],
        "send": [],
        "risk_level": "normal",
    }
    page.goto(URL)
    say(page, "[TEST] 내일 기침 시럽 먹여 주세요")
    card = cards(page)
    card.wait_for()
    card.get_by_label("양", exact=True).fill("2.5ml")
    card.get_by_label("시간", exact=True).fill("간식 먹은 뒤")

    say(page, "[TEST] 오늘 식단 뭐예요?")
    page.get_by_text("식단", exact=False).first.wait_for()
    page.wait_for_function("() => !document.querySelector('[aria-label=\"입력 중\"]')")
    assert card.count() == 1
    assert card.get_by_label("약", exact=True).input_value() == "기침 시럽"
    assert card.get_by_label("양", exact=True).input_value() == "2.5ml"
    assert card.get_by_label("시간", exact=True).input_value() == "간식 먹은 뒤"
    above = page.evaluate(
        """() => {
          const me = [...document.querySelectorAll('.bubble.me')].find(el => el.textContent.includes('식단'));
          const card = document.querySelector('[aria-label="보내기 전에 확인"]');
          return !!(me && card && (me.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING));
        }"""
    )
    assert above, "조회 질문과 답은 열린 카드 위에 들어가야 해요"
    assert not seen["console"] and not seen["http"], seen


def test_ai_failure_while_card_open_keeps_card(tour, planner):
    """⑤ 카드 연 채 AI 실패 → 카드 유지 + 아직 보내지 않은 글 안내와 그대로 전하기."""
    page, seen = tour
    tomorrow = day(1)
    planner.plans["기침 시럽"] = {
        "look": [],
        "send": [
            {
                "type": "medication",
                "quote": "[TEST] 내일 기침 시럽 먹여 주세요",
                "date": tomorrow,
                "care": {"medication_name": "기침 시럽"},
            }
        ],
        "risk_level": "normal",
    }
    page.goto(URL)
    say(page, "[TEST] 내일 기침 시럽 먹여 주세요")
    card = cards(page)
    card.wait_for()
    card.get_by_label("양", exact=True).fill("2.5ml")

    say(page, "[TEST] 알 수 없는 말이라 시간 초과")
    page.get_by_text("아직 보내지 않은 글이 있어요", exact=False).wait_for()
    page.get_by_role("button", name="선생님께 그대로 전하기").wait_for()
    assert card.count() == 1
    page.get_by_role("button", name="선생님께 그대로 전하기").click()
    page.get_by_text("선생님께 그대로 전하기", exact=False).wait_for(state="detached")
    assert card.count() == 2, "그 글을 전할 카드와 아직 보내지 않은 약 카드"
    assert card.last.get_by_label("약", exact=True).input_value() == "기침 시럽"
    assert card.last.get_by_label("양", exact=True).input_value() == "2.5ml"
    assert not seen["console"] and not seen["http"], seen


def test_one_request_keeps_the_whole_message_and_cancel_still_works_with_a_card_open(tour, planner):
    """⑥ 부탁이 하나면 쓴 글 그대로 카드에 남고, 카드를 연 채 취소를 말하면 취소 답이 나오고 카드도 남아요."""
    page, seen = tour
    said = "[TEST] 안녕하세요 선생님. 내일 기침 시럽 먹여 주세요. 늘 감사해요"
    planner.plans["기침 시럽"] = {"look": [], "send": [{"type": "medication", "quote": "내일 기침 시럽 먹여 주세요.", "date": day(1),
                                                    "care": {"medication_name": "기침 시럽"}}], "risk_level": "normal"}
    planner.plans["취소"] = {"look": [], "patches": [], "send": [], "cancel": "consultation", "risk_level": "normal"}
    page.goto(URL)
    say(page, said)
    cards(page).wait_for()
    assert said in [box.input_value() for box in cards(page).locator("textarea").all()]
    say(page, "[TEST] 전에 말한 상담은 취소할게요")
    page.get_by_text("선생님께 취소 뜻을 전할까요?", exact=False).wait_for()
    assert cards(page).count() == 2, "취소 뜻을 전할 카드와 아직 보내지 않은 약 카드"
    assert cards(page).last.get_by_label("약", exact=True).input_value() == "기침 시럽"
    assert page.get_by_text("아직 보내지 않은 글이 있어요", exact=False).count() == 0
    assert not seen["console"] and not seen["http"], seen
