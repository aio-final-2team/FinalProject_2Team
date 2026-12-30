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


def test_multichild_sibling_copy_and_named_other_child_cancel(tour, planner, client):
    """[TEST] #1: 형제 복사본(copied_from)은 함께 보여 주고, '둘째 하원 취소'는 첫째 대신 둘째 것만 취소해요."""
    from tests.integration.api.helpers import BASE

    page, seen = tour
    today = kst_today().isoformat()
    token = client.post(f"{BASE}/auth/login", json={"login_id": "parent01", "password": seed.DEMO_PASSWORD}).json()["access_token"]
    me = client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {token}"}).json()
    first = me["children"][0]
    second_id = "6a2e8de4-0869-4bff-85e2-bd61d036d18c"
    second = dict(first, id=second_id, display_name="둘째")
    page.route("**/api/v1/me", lambda r: r.fulfill(json=dict(me, children=[first, second])))

    med_a_id = "00000000-0000-4000-8000-0000000001a1"
    med_b_id = "00000000-0000-4000-8000-0000000001a2"
    pick_a_id = "00000000-0000-4000-8000-0000000001b1"
    pick_b_id = "00000000-0000-4000-8000-0000000001b2"
    items = [
        {"id": med_a_id, "type": "medication", "title": "[TEST] 감기약 5ml", "status": "received", "status_label": "접수됨", "updated_at": f"{today}T10:00:00+09:00", "next_action": None, "hold_until": None, "child_id": first["id"], "child_name": first["display_name"], "care_date": today},
        {"id": med_b_id, "type": "medication", "title": "[TEST] 감기약 5ml", "status": "received", "status_label": "접수됨", "updated_at": f"{today}T10:00:01+09:00", "next_action": None, "hold_until": None, "child_id": second_id, "child_name": "둘째", "care_date": today, "copied_from": med_a_id},
        {"id": pick_a_id, "type": "pickup", "title": "[TEST] 첫째 하원", "status": "received", "status_label": "접수됨", "updated_at": f"{today}T10:05:00+09:00", "next_action": None, "hold_until": None, "child_id": first["id"], "child_name": first["display_name"], "care_date": today},
        {"id": pick_b_id, "type": "pickup", "title": "[TEST] 둘째 하원", "status": "received", "status_label": "접수됨", "updated_at": f"{today}T10:06:00+09:00", "next_action": None, "hold_until": None, "child_id": second_id, "child_name": "둘째", "care_date": today},
    ]
    cancelled_ids = []
    page.route("**/api/v1/requests?size=100", lambda r: r.fulfill(json={"items": items, "total": len(items), "page": 1, "size": 100}))
    page.route("**/api/v1/requests/*/cancel", lambda r: (cancelled_ids.append(r.request.url.split("/")[-2]), r.fulfill(json={"ok": True}))[1])

    planner.plans["감기약"] = {"look": [], "send": None, "cancel": "medication", "risk_level": "normal"}
    planner.plans["둘째 하원"] = {"look": [], "send": None, "cancel": "pickup", "risk_level": "normal"}
    page.goto(URL)

    # 첫째가 선택된 상태에서 형제 복사 약 취소를 말하면 두 아이 모두 아이 이름과 함께 나와요.
    say(page, "[TEST] 아까 감기약 취소해 주세요")
    card = page.get_by_role("region", name="취소할 부탁 확인").last
    card.wait_for()
    txt = card.inner_text()
    assert first["display_name"] in txt and "둘째" in txt, txt
    assert card.get_by_role("button", name="취소하기").count() == 2

    # 첫째가 선택된 상태에서 '둘째 하원 취소'를 말하면 둘째 것만 뜨고 둘째 것만 취소해요.
    say(page, "[TEST] 둘째 하원 취소해 주세요")
    card2 = page.get_by_role("region", name="취소할 부탁 확인").nth(1)
    card2.wait_for()
    assert "둘째" in card2.inner_text() and "첫째 하원" not in card2.inner_text()
    assert card2.get_by_role("button", name="취소하기").count() == 1
    card2.get_by_role("button", name="취소하기").click()
    card2.get_by_text("취소했다고 선생님께 알렸어요.").wait_for()
    assert cancelled_ids == [pick_b_id], cancelled_ids


def test_urgent_with_cancel_shows_call_card_first_and_cancel_card_together(tour, planner):
    """[TEST] #2: 급한 글에 취소가 섞이면 전화 안내가 먼저 나오고 취소 카드와 긴급 확인 카드가 같이 떠요."""
    page, seen = tour
    today = kst_today().isoformat()
    planner.plans["감기약"] = {"look": [], "send": {"type": "medication", "date": today, "care": {"medication_name": "감기약"}}, "risk_level": "normal"}
    planner.plans["토했어요"] = {"look": [], "send": {"type": "inquiry", "date": None}, "adds_to_sent": True, "cancel": "medication", "risk_level": "urgent"}
    page.goto(URL)
    say(page, "[TEST] 오늘 점심 감기약 5ml 먹여 주세요")
    _send_draft(page)
    page.get_by_text("투약으로 선생님께 전했어요").wait_for()

    say(page, "[TEST] 그 약 먹고 토했어요. 남은 약 취소해 주세요")
    call = page.get_by_text("원에 전화하기").first
    call.wait_for()
    cancel_card = page.get_by_role("region", name="취소할 부탁 확인")
    cancel_card.wait_for()
    draft_card = page.get_by_role("region", name="보내기 전에 확인")
    draft_card.wait_for()
    assert call.bounding_box()["y"] < cancel_card.bounding_box()["y"] < draft_card.bounding_box()["y"]
    assert page.get_by_text("선생님께 덧붙여 전했어요.").count() == 0
    assert not seen["console"] and not seen["http"], seen


def test_open_other_and_started_consult_cancel_send_without_409_prev(tour, planner):
    """[TEST] #3: 확정 전 상담 신청·이미 시작한 상담 취소 문의는 열린 요청을 prev로 넘기지 않아 409 없이 보내져요."""
    page, seen = tour
    today = kst_today().isoformat()
    writes = _track_writes(page)
    open_id = "00000000-0000-4000-8000-0000000002c1"
    open_consult = {
        "id": open_id,
        "type": "consultation",
        "title": "[TEST] 상담 신청",
        "status": "needs_info",
        "status_label": "시간 고르기",
        "updated_at": f"{today}T10:00:00+09:00",
        "next_action": "시간을 골라 주세요",
        "hold_until": None,
        "child_id": str(seed.CHILD),
    }
    page.route("**/api/v1/requests?size=100", lambda r: r.fulfill(json={"items": [open_consult], "total": 1, "page": 1, "size": 100}))
    page.route(
        f"**/api/v1/requests/{open_id}",
        lambda r: r.fulfill(json={"request": {**open_consult, "body": "[TEST] 상담 신청", "missing_fields": [], "parent_confirmed_at": None, "created_at": f"{today}T09:50:00+09:00"}, "messages": [], "timeline": []}),
    )
    planner.plans["상담 취소"] = {"look": [], "send": None, "cancel": "consultation", "risk_level": "normal"}
    page.goto(URL)
    say(page, "[TEST] 신청한 상담 취소하고 싶어요")
    _send_draft(page)
    page.get_by_text("문의로 선생님께 전했어요").wait_for()
    sent = next(body for _, p, body in writes if p == "requests")
    assert sent.get("previous_request_id") is None, sent
    assert not seen["console"] and not seen["http"], seen


def test_cancel_card_does_not_revive_and_partial_keep_preserves_cancelled_result(tour, planner):
    """[TEST] #5: 닫은 취소 카드는 뒤로가기 때 되살아나지 않고, 2건 중 1건 취소 뒤 '그대로 둘게요'는 취소 결과를 지켜요."""
    page, seen = tour
    today = kst_today().isoformat()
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

    say(page, "[TEST] 아까 그거 취소해 주세요")
    card = page.get_by_role("region", name="취소할 부탁 확인")
    card.wait_for()
    card.get_by_role("button", name="취소하기").first.click()
    card.get_by_text("취소했다고 선생님께 알렸어요.").wait_for()
    card.get_by_role("button", name="그대로 둘게요").click()
    # 방금 취소한 1건 결과는 남아 있고, 남은 1건의 취소 단추는 사라져요.
    assert card.get_by_text("취소했다고 선생님께 알렸어요.").count() == 1
    assert card.get_by_text("이 부탁은 그대로 둘게요.").count() == 1
    assert card.get_by_role("button", name="취소하기").count() == 0

    # 다른 화면에 갔다가 뒤로 오면 취소 카드 단추가 되살아나지 않아요.
    page.goto("http://localhost/parent/home")
    page.go_back()
    page.wait_for_url("**/parent/buddy**")
    page.locator(".bubble.me", has_text="[TEST] 아까 그거 취소해 주세요").wait_for()
    assert page.get_by_role("region", name="취소할 부탁 확인").count() == 0
    assert not seen["console"] and not seen["http"], seen


def test_cancel_and_new_request_in_one_message_shows_both_cards(tour, planner):
    """[TEST] #8: 취소와 새 하원 부탁이 한 문장에 있으면 취소 카드와 보내기 전 확인 카드가 둘 다 떠요."""
    page, seen = tour
    today = kst_today().isoformat()
    planner.plans["감기약"] = {"look": [], "send": {"type": "medication", "date": today, "care": {"medication_name": "감기약"}}, "risk_level": "normal"}
    planner.plans["대신"] = {
        "look": [],
        "send": {"type": "pickup", "date": today, "care": {"pickup_relation": "할머니"}},
        "cancel": "medication",
        "adds_to_sent": False,
        "risk_level": "normal",
    }
    page.goto(URL)
    say(page, "[TEST] 오늘 점심 감기약 먹여 주세요")
    _send_draft(page)
    page.get_by_text("투약으로 선생님께 전했어요").wait_for()

    say(page, "[TEST] 아까 약 취소하고 대신 오늘 23시 50분에 할머니가 데리러 가요")
    page.get_by_role("region", name="취소할 부탁 확인").wait_for()
    draft = page.get_by_role("region", name="보내기 전에 확인")
    draft.wait_for()
    assert draft.get_by_role("textbox", name="관계").input_value() == "할머니"
    assert not seen["console"] and not seen["http"], seen
