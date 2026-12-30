"""[TEST] 보호자가 말로 취소를 요청하면 덧붙이지 않고 확인 카드로 보여 주며, 단추를 눌러야 취소돼요."""

import json

from app.core.parent_ask import kst_today
from app.mock import seed
from tests.integration.api.parent_confirm import send_button
from tests.integration.api.test_buddy_ask import planner as planner, say
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour

URL = "http://localhost/parent/buddy"


def _send_draft(page):
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    send_button(card).click()
    card.wait_for(state="detached")


def _track_writes(page):
    writes = []
    page.on(
        "request",
        lambda r: writes.append((r.method, r.url.split("/api/v1/")[-1], json.loads(r.post_data or "null")))
        if r.method == "POST" and "/api/v1/requests" in r.url
        else None,
    )
    return writes


def test_spoken_cancel_shows_card_and_waits_for_button(tour, planner):
    """[TEST] 하원 요청 뒤 '아까 그거 취소해 주세요'는 자동 덧붙이기 없이 확인 카드만 띄우고, 단추를 눌러야 취소해요."""
    page, seen = tour
    today = kst_today().isoformat()
    writes = _track_writes(page)
    planner.plans["할머니"] = {"look": [], "send": {"type": "pickup", "date": today, "care": {"pickup_relation": "할머니"}}, "risk_level": "normal"}
    planner.plans["취소해"] = {"look": [], "send": None, "cancel": "pickup", "adds_to_sent": False, "risk_level": "normal"}
    page.goto(URL)
    say(page, "[TEST] 오늘 23시 50분 할머니 하원 부탁드려요")
    _send_draft(page)
    page.get_by_text("하원으로 선생님께 전했어요").wait_for()
    writes.clear()

    say(page, "[TEST] 아까 그거 취소해 주세요")
    card = page.get_by_role("region", name="취소할 부탁 확인")
    card.wait_for()
    # 단추를 누르기 전에는 덧붙이기도 취소도 호출하지 않아요.
    assert [p for _, p, _ in writes] == [], writes
    assert page.get_by_text("선생님께 덧붙여 전했어요.").count() == 0

    card.get_by_role("button", name="취소하기").click()
    card.get_by_text("취소했다고 선생님께 알렸어요.").wait_for()
    assert any(p.endswith("/cancel") for _, p, _ in writes), writes
    assert not any(p.endswith("/messages") for _, p, _ in writes), writes
    assert not [c for c in seen["console"] if "409" not in c], seen


def test_keep_button_does_not_cancel(tour, planner):
    """[TEST] '그대로 둘게요'를 누르면 취소 API를 부르지 않아요."""
    page, seen = tour
    today = kst_today().isoformat()
    writes = _track_writes(page)
    planner.plans["할머니"] = {"look": [], "send": {"type": "pickup", "date": today, "care": {"pickup_relation": "할머니"}}, "risk_level": "normal"}
    planner.plans["취소해"] = {"look": [], "send": None, "cancel": "pickup", "risk_level": "normal"}
    page.goto(URL)
    say(page, "[TEST] 오늘 23시 50분 할머니 하원")
    _send_draft(page)
    page.get_by_text("하원으로 선생님께 전했어요").wait_for()
    writes.clear()

    say(page, "[TEST] 아까 하원 취소해 주세요")
    card = page.get_by_role("region", name="취소할 부탁 확인")
    card.wait_for()
    card.get_by_role("button", name="그대로 둘게요").click()
    page.get_by_text("그대로 둘게요.").wait_for()
    assert writes == [], writes
    assert not seen["console"] and not seen["http"], seen


def test_two_cancelable_requests_let_parent_pick_one(tour, planner):
    """[TEST] 취소할 수 있는 부탁이 둘(투약·하원)이면 둘 다 보여 주고 고른 하나만 취소해요."""
    page, seen = tour
    today = kst_today().isoformat()
    writes = _track_writes(page)
    planner.plans["감기약"] = {"look": [], "send": {"type": "medication", "date": today, "care": {"medication_name": "감기약"}}, "risk_level": "normal"}
    planner.plans["할머니"] = {"look": [], "send": {"type": "pickup", "date": today, "care": {"pickup_relation": "할머니"}}, "risk_level": "normal"}
    planner.plans["취소해"] = {"look": [], "send": None, "cancel": "any", "risk_level": "normal"}
    page.goto(URL)
    say(page, "[TEST] 오늘 점심 감기약 먹여 주세요")
    _send_draft(page)
    page.get_by_text("투약으로 선생님께 전했어요").wait_for()
    say(page, "[TEST] 오늘 23시 50분 할머니 하원 부탁드려요")
    _send_draft(page)
    page.get_by_text("하원으로 선생님께 전했어요").wait_for()
    writes.clear()

    say(page, "[TEST] 아까 그거 취소해 주세요")
    card = page.get_by_role("region", name="취소할 부탁 확인")
    card.wait_for()
    assert card.get_by_role("button", name="취소하기").count() == 2
    assert "감기약" in card.inner_text() and "할머니" in card.inner_text()
    # 첫 번째만 취소해요.
    card.get_by_role("button", name="취소하기").first.click()
    card.get_by_text("취소했다고 선생님께 알렸어요.").wait_for()
    cancels = [p for _, p, _ in writes if p.endswith("/cancel")]
    assert len(cancels) == 1, writes
    assert not seen["console"] and not seen["http"], seen


def test_completed_request_explains_irreversible_and_offers_teacher_card(tour, planner):
    """[TEST] 이미 투약을 마친 요청을 취소해 달라고 하면 못 되돌린다고 알리고 선생님께 전할 카드를 띄워요."""
    page, seen = tour
    today = kst_today().isoformat()
    done_item = {
        "id": "00000000-0000-4000-8000-0000000000c1",
        "type": "medication",
        "title": "[TEST] 해열제 투약",
        "status": "completed",
        "status_label": "완료",
        "updated_at": f"{today}T12:00:00+09:00",
        "next_action": None,
        "hold_until": None,
        "child_id": str(seed.CHILD),
        "care_date": today,
    }
    page.route("**/api/v1/requests?size=100", lambda r: r.fulfill(json={"items": [done_item], "total": 1, "page": 1, "size": 100}))
    planner.plans["취소해"] = {"look": [], "send": None, "cancel": "medication", "risk_level": "normal"}
    page.goto(URL)
    say(page, "[TEST] 해열제 취소해 주세요")
    page.get_by_text("이미 투약을 마쳐서 취소할 수 없어요.").wait_for()
    draft = page.get_by_role("region", name="보내기 전에 확인")
    draft.wait_for()
    assert not seen["console"] and not seen["http"], seen


def test_cancel_409_offers_tell_teacher_button(tour, planner):
    """[TEST] 취소 카드가 뜬 뒤 선생님이 먼저 완료해 409가 나면 안내와 '선생님께 전하기' 단추를 보여 줘요."""
    page, seen = tour
    today = kst_today().isoformat()
    planner.plans["할머니"] = {"look": [], "send": {"type": "pickup", "date": today, "care": {"pickup_relation": "할머니"}}, "risk_level": "normal"}
    planner.plans["취소해"] = {"look": [], "send": None, "cancel": "pickup", "risk_level": "normal"}
    page.route("**/api/v1/requests/*/cancel", lambda r: r.fulfill(status=409, json={"error": {"code": "INVALID_TRANSITION", "message": "[TEST]"}}))
    page.goto(URL)
    say(page, "[TEST] 오늘 23시 50분 할머니 하원")
    _send_draft(page)
    page.get_by_text("하원으로 선생님께 전했어요").wait_for()

    say(page, "[TEST] 아까 그거 취소해 주세요")
    card = page.get_by_role("region", name="취소할 부탁 확인")
    card.wait_for()
    card.get_by_role("button", name="취소하기").click()
    card.get_by_text("선생님이 이미 처리해서 취소할 수 없어요.").wait_for()
    card.get_by_role("button", name="선생님께 전하기").click()
    page.get_by_role("region", name="보내기 전에 확인").wait_for()
    assert not [c for c in seen["console"] if "409" not in c], seen


def test_non_cancel_question_and_edit_keep_existing_flow(tour, planner):
    """[TEST] '취소한 거 아니죠?'와 '취소 말고 시간만 바꿔 주세요'는 취소 카드를 띄우지 않아요."""
    page, seen = tour
    today = kst_today().isoformat()
    planner.plans["할머니"] = {"look": [], "send": {"type": "pickup", "date": today, "care": {"pickup_relation": "할머니"}}, "risk_level": "normal"}
    planner.plans["아니죠"] = {"look": [{"what": "pickup", "from": today, "to": today}], "send": None, "risk_level": "normal"}
    planner.plans["시간만"] = {"look": [], "send": None, "adds_to_sent": True, "risk_level": "normal"}
    page.goto(URL)
    say(page, "[TEST] 오늘 23시 50분 할머니 하원")
    _send_draft(page)
    page.get_by_text("하원으로 선생님께 전했어요").wait_for()

    say(page, "[TEST] 취소한 거 아니죠?")
    page.wait_for_function("() => !document.querySelector('[aria-label=\"입력 중\"]')")
    assert page.get_by_role("region", name="취소할 부탁 확인").count() == 0

    say(page, "[TEST] 취소 말고 시간만 바꿔 주세요")
    page.get_by_text("선생님께 덧붙여 전했어요.").wait_for()
    assert page.get_by_role("region", name="취소할 부탁 확인").count() == 0
    assert not seen["console"] and not seen["http"], seen
