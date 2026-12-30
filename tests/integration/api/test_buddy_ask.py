"""[TEST] 빌드한 웹 '묻고 전하기'를 누른다. AI는 가짜로 계획만 내고, 화면은 기존 API에서 찾은 것을 보여 준다(폭 390·1280)."""

from tests.integration.api.parent_confirm import send_button, chat_send, submit_payload

import json

import pytest

from agents import ask as entry
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour


class Planner:
    plans, sent = {}, []

    def __init__(self, role, **_):
        pass

    def json(self, system, user):
        text = json.loads(user)["text"]
        Planner.sent.append(user)
        plan = next((p for key, p in Planner.plans.items() if key in text), None)
        if plan is None:
            raise TimeoutError("[TEST] 8초 넘음")
        return plan


@pytest.fixture
def planner(monkeypatch):
    Planner.plans, Planner.sent = {}, []
    monkeypatch.setattr(entry, "OpenAIModel", Planner)
    return Planner


def details(page, items):
    """목록에 넣은 가짜 요청을 눌러 보거나 화면이 상세를 읽어도 404가 나지 않게 같은 값으로 답한다"""
    def answer(route):
        row = next(r for r in items() if r["id"] == route.request.url.rsplit("/", 1)[1])
        route.fulfill(json={"request": row, "messages": [], "linked": [], "care": None, "consultation": None, "sources": []})
    for row in items():
        page.route(f"**/api/v1/requests/{row['id']}", answer)


def say(page, text):
    box = page.get_by_label("유치온 친구에게 말하기")
    box.click()
    box.fill(text)
    chat_send(page).click()
    # 한 번 눌러 보내지고, 입력창은 포커스를 잃지 않는다(글자판이 내려가며 첫 누름이 빗나가던 것)
    page.locator(".bubble.me", has_text=text).wait_for()
    assert box.input_value() == ""
    assert page.evaluate("document.activeElement?.getAttribute('aria-label')") == "유치온 친구에게 말하기"


def test_typed_chip_label_keeps_the_open_pickup_form_and_uses_the_plan(tour):
    """[TEST] 칩과 같은 글을 직접 써도 하원 양식을 답장 입력으로 바꾸지 않는다."""
    page, seen = tour
    held = []
    from app.core.parent_ask import kst_today
    page.clock.set_fixed_time(f"{kst_today()}T09:00:00+09:00")
    page.route("**/api/v1/parent/ask", lambda r: held.append(r))
    page.goto("http://localhost/parent/buddy?type=pickup&form=1")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.get_by_label("오는 분", exact=True).fill("[TEST] 보호자")
    card.get_by_label("시간", exact=True).fill("16:30")
    say(page, "선생님께 답장 쓸게요")
    page.wait_for_timeout(600)
    assert len(held) == 1, "[TEST] 직접 쓴 글은 서버 계획으로 보내야 해요"
    assert held[0].request.post_data_json["text"] == "선생님께 답장 쓸게요"
    assert card.get_by_label("오는 분", exact=True).input_value() == "[TEST] 보호자"
    assert card.get_by_label("시간", exact=True).input_value() == "16:30"
    held[0].fulfill(json={"source": "ai", "look": [], "send": {"type": "pickup", "date": None}, "risk_level": "normal"})
    page.wait_for_function("() => document.querySelector('textarea')?.value === '선생님께 답장 쓸게요'")
    payload=submit_payload(page)
    assert payload["type"] == "pickup" and payload["body"] == "선생님께 답장 쓸게요"
    assert not seen["console"] and not seen["http"], seen


def test_clicked_reply_chip_keeps_typed_text_and_opens_the_reply_form(tour, client, teacher, parent):
    """[TEST] 실제 답장 칩만 답장 입력을 열고, 입력창에 쓰던 같은 문구도 남긴다."""
    page, seen = tour
    asks = []
    page.on("request", lambda r: asks.append(r) if r.url.endswith("/api/v1/parent/ask") else None)
    from tests.integration.api.test_daily_notes import sent_child_note
    note = sent_child_note(client, teacher)
    page.goto(f"http://localhost/parent/buddy?note={note['note_date']}")
    box = page.get_by_label("유치온 친구에게 말하기")
    text = "선생님께 답장 쓸게요"
    box.fill(text)
    page.get_by_role("button", name=text, exact=True).click()
    page.get_by_text("선생님께 남길 답장을 적어 주세요.", exact=True).wait_for()
    assert box.input_value() == text and not asks
    say(page, "[TEST] 내일은 조금 늦어요.")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    assert not card.get_by_role("group", name="요청 종류").count()  # #937: 종류 이름 대신 전송 경로를 확인해요.
    assert card.get_by_label("선생님께 보낼 말").input_value() == "[TEST] 내일은 조금 늦어요."
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/daily-notes/{note['id']}/replies")) as done:
        card.get_by_role("button", name="보내기", exact=True).click()
    assert done.value.status == 202
    detail = client.get(f"{BASE}/requests/{done.value.json()['request_id']}", headers=parent).json()
    assert detail["request"]["type"] == "inquiry" and detail["request"]["source_note"]["note_id"] == note["id"]
    assert not asks and not seen["console"] and not seen["http"], seen


PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cf00000301010018dd8db00000000049454e44ae426082")


def test_photos_this_week_include_teacher_class_photos(tour, planner):
    """선생님이 보낸 반 사진(GET /class-photos)도 같이 센다. 앨범(보호자 글 사진)만 보면 '없어요'가 나왔다"""
    page, seen = tour
    from app.core.parent_ask import kst_today
    from app.mock import seed
    today = kst_today().isoformat()
    planner.plans["찍은사진"] = {"look": [{"what": "photos", "from": today, "to": today}], "send": None, "risk_level": "normal"}
    items = [{"id": f"00000000-0000-4000-8000-00000000000{i}", "classroom_id": str(seed.CLASS_STAR), "taken_on": today, "status": "published",
              "media_type": "image/png", "size_bytes": 1, "blur_score": None, "file_url": f"/api/v1/class-photos/00000000-0000-4000-8000-00000000000{i}/file"} for i in (1, 2)]
    page.route("**/api/v1/class-photos", lambda r: r.fulfill(json={"items": items}))
    page.route("**/api/v1/class-photos/*/file", lambda r: r.fulfill(body=PNG, content_type="image/png"))
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 이번주 하늘이 찍은사진 있으면 모아서 보내줘")
    page.get_by_text("하늘이 사진이 2장 있어요").wait_for()
    assert "하늘" not in planner.sent[0]  # 이 아이 이름도 가려서 보낸다
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_medication_today_shows_the_request_status_before_the_note_arrives(tour, planner, client, parent):
    """알림장은 오후에 온다. 낮에 '약 먹었어요?'는 그날 낸 투약 요청과 상태를 먼저 보여 준다"""
    from app.core.parent_ask import kst_today
    from app.mock import seed
    made = client.post(f"{BASE}/requests", headers=parent, json={"client_request_id": "test-buddy-med-1", "type": "medication",
                       "body": "[TEST] 점심 먹고 시럽 먹여 주세요", "child_id": str(seed.CHILD)})
    assert made.status_code == 202, made.text
    page, seen = tour
    today = kst_today().isoformat()
    planner.plans["약 먹었"] = {"look": [{"what": "medication", "from": today, "to": today}], "send": None, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 오늘 약 먹었어요?")
    page.get_by_text("투약 요청이 1건 있어요").wait_for()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_two_looks_both_empty_open_the_ask_card_once(tour, planner):
    page, seen = tour
    planner.plans["버스"] = {"look": [{"what": "calendar", "from": "2030-01-01", "to": "2030-01-02"},
                                      {"what": "notices", "from": "2030-01-01", "to": "2030-01-02"}], "send": None, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 버스 소풍 일정이랑 내가 보낸 거")
    page.get_by_role("region", name="보내기 전에 확인").wait_for()
    page.wait_for_timeout(500)
    assert page.get_by_role("region", name="보내기 전에 확인").count() == 1
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_supplies_this_week_answers_from_notes(tour, planner):
    page, seen = tour
    planner.plans["준비물좀"] = {"look": [{"what": "supplies", "from": "2026-12-21", "to": "2026-12-24"}], "send": None, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 이번주에 챙겨갔던 준비물좀 알려주라")
    page.get_by_text("알림장").filter(has_text="준비물").first.wait_for()
    assert "선생님께 여쭤볼까요" not in page.locator(".bubble.them").first.inner_text()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_pickup_whose_day_is_unclear_is_asked_not_sent_as_today(tour, planner):
    """[TEST] 날 이야기가 있는데 못 읽으면 오늘로 두지 않고, 보내기 전 카드에서 언제인지 묻는다"""
    page, seen = tour
    planner.plans["졸업사진"] = {"look": [], "send": {"type": "pickup", "date": None, "date_unclear": True}, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 졸업사진 찍는 날 4시에 데리러 갈게요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    assert "언제 할 일인가요?" in card.inner_text(), card.inner_text()
    send_button(card).click()
    card.get_by_text("언제 할 일인지 날짜를 골라 주세요.").wait_for()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_medication_with_dose_opens_card_with_date(tour, planner):
    page, seen = tour
    from app.core.parent_ask import kst_today
    planner.plans["5ml"] = {"look": [], "send": {"type": "medication", "date": kst_today().isoformat(), "care": {"medication_name": "감기약", "medication_dose": "5ml", "medication_time": "간식 먹은 뒤"}}, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 간식 먹은 뒤 감기약 5ml 먹여 주세요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    text = card.inner_text()
    assert "오늘(" in text, text
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/requests")) as done:
        card.get_by_role("button", name="보내기", exact=True).click()
    assert done.value.status == 202
    payload = done.value.request.post_data_json
    assert (payload["type"], payload["care_date"], payload["medication_dose"]) == ("medication", kst_today().isoformat(), "5ml")
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_model_down_lets_the_parent_pick_the_kind_instead_of_guessing_from_words(tour, planner):
    """AI가 답하지 못하면 낱말로 종류를 정하지 않아요. "약을 보내려면 어떻게"가 투약 카드로 열리던 것(12/24 QA)"""
    page, seen = tour
    posts = []
    page.on("request", lambda r: posts.append(r.url.split("localhost")[-1]) if r.method == "POST" else None)
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 감기약을 보내려면 어떻게 해야 해요?")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    assert f"{BASE}/parent/ask" in posts
    # #937: 못 정한 종류는 문의로 전하고, 보호자 글을 그대로 보존해요.
    assert not card.get_by_role("group", name="요청 종류").count()
    assert not card.get_by_role("textbox", name="오는 분", exact=True).count()
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/requests")) as done:
        card.get_by_role("button", name="보내기", exact=True).click()
    assert done.value.status == 202
    payload = done.value.request.post_data_json
    assert payload["type"] == "inquiry" and payload["body"] == "[TEST] 감기약을 보내려면 어떻게 해야 해요?"
    assert "care_date" not in payload
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_model_down_still_sends_a_hurt_child_to_the_teacher_first(tour, planner):
    page, seen = tour
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 하늘이가 어제 원에서 다쳤어요")
    page.get_by_text("선생님이 바로 확인하실 수 있게 먼저 전해 드릴게요").wait_for()
    card = page.get_by_role("region", name="보내기 전에 확인")
    assert not card.get_by_role("group", name="요청 종류").count()
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/requests")) as done:
        card.get_by_role("button", name="보내기", exact=True).click()
    assert done.value.status == 202
    assert done.value.request.post_data_json["type"] == "inquiry"
    assert done.value.request.post_data_json["body"] == "[TEST] 하늘이가 어제 원에서 다쳤어요"
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_one_photo_source_failing_is_not_called_empty(tour, planner):
    """반 사진만 못 불러오고 앨범이 비면 '없어요'가 아니라 '다 불러오지 못했어요'"""
    page, seen = tour
    from app.core.parent_ask import kst_today
    today = kst_today().isoformat()
    planner.plans["찍은사진"] = {"look": [{"what": "photos", "from": today, "to": today}], "send": None, "risk_level": "normal"}
    page.route("**/api/v1/class-photos", lambda r: r.fulfill(status=500, json={"error": {"code": "INTERNAL"}}))
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 오늘 찍은사진 보여줘")
    page.get_by_text("사진을 다 불러오지 못했어요").wait_for(timeout=30000)
    assert "사진은 아직 없어요" not in page.locator("main").inner_text()
    assert not page.get_by_role("region", name="보내기 전에 확인").count()


@pytest.mark.parametrize("said,want", [("4시45에", "16:45"), ("4시 반쯤", "16:30"), ("4시 10분 전에", ""), ("3시에서 4시 사이에", "")])
def test_pickup_time_fills_only_when_the_whole_time_is_read(tour, planner, said, want):
    """'4시45'를 16:00으로, '3시에서 4시 사이'를 15:00으로 채우던 것. 다 못 읽으면 비워 두고 몇 시인지 묻는다"""
    page, seen = tour
    from app.core.parent_ask import kst_today
    planner.plans["데리러"] = {"look": [], "send": {"type": "pickup", "date": kst_today().isoformat()}, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, f"[TEST] 오늘 할머니가 {said} 데리러 가요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    assert card.get_by_label("시간", exact=True).input_value() == want
    assert (card.get_by_text("몇 시인지 적어 주세요").count() == 1) == (not want)
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_next_week_consultation_found_by_booked_time(tour, planner):
    """2주 전에 신청해 다음 주로 잡힌 상담. 보낸 날로 거르면 안 보였다. 아직 안 잡힌 상담은 진행 중이면 보인다"""
    from datetime import timedelta
    from app.core.parent_ask import kst_today
    from app.mock import seed
    today = kst_today()
    monday = today - timedelta(days=today.weekday()) + timedelta(days=7)
    old = f"{(today - timedelta(days=14)).isoformat()}T01:00:00Z"
    row = {"type": "consultation", "status": "sent_or_booked", "status_label": "예약 확정", "updated_at": old, "created_at": old,
           "next_action": None, "hold_until": None, "child_id": str(seed.CHILD), "child_name": None}
    items = [{**row, "id": "00000000-0000-4000-8000-0000000000c1", "title": "[TEST] 친구 관계 상담", "consult_start": f"{(monday + timedelta(days=1)).isoformat()}T06:00:00Z"},
             {**row, "id": "00000000-0000-4000-8000-0000000000c2", "title": "[TEST] 지난 상담", "status": "completed", "consult_start": None}]
    page, seen = tour
    page.route("**/api/v1/requests?size=100", lambda r: r.fulfill(json={"items": items, "total": 2, "page": 1, "size": 100}))
    details(page, lambda: items)
    planner.plans["상담 언제"] = {"look": [{"what": "consultation", "from": monday.isoformat(), "to": (monday + timedelta(days=6)).isoformat()}],
                                 "send": None, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 다음 주 상담 언제예요?")
    page.get_by_text("15:00에 잡혀 있어요").wait_for()
    main = page.locator("main").inner_text()
    assert "친구 관계 상담" in main and "지난 상담" not in main, main
    assert not page.get_by_role("region", name="보내기 전에 확인").count()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


@pytest.mark.parametrize("asked", ["any", "before", "elsewhere", "none"])
def test_a_past_consultation_is_found_with_its_day(tour, planner, asked):
    """지난 상담을 물으면 언제 한 상담인지와, 나눈 이야기는 선생님께 여쭤볼 수 있다는 말이 나와요. 물은 때에 없으면 다른 때 한 상담을 알려 줘요"""
    from datetime import timedelta
    from app.core.parent_ask import kst_today
    from app.mock import seed
    today = kst_today()
    back = lambda n: today - timedelta(days=n)  # noqa: E731
    row = {"type": "consultation", "status": "sent_or_booked", "status_label": "예약 확정", "updated_at": f"{back(60)}T01:00:00Z", "created_at": f"{back(60)}T01:00:00Z",
           "next_action": None, "hold_until": None, "child_id": str(seed.CHILD), "child_name": None}
    items = [{**row, "id": "00000000-0000-4000-8000-0000000000d1", "title": "[TEST] 주사위 놀이", "consult_start": f"{back(20)}T06:00:00Z"},
             {**row, "id": "00000000-0000-4000-8000-0000000000d2", "title": "[TEST] 첫 적응", "status": "completed", "status_label": "완료", "consult_start": f"{back(50)}T01:30:00Z"},
             {**row, "id": "00000000-0000-4000-8000-0000000000d3", "title": "[TEST] 취소한 것", "status": "rejected", "status_label": "상담 취소됨", "resolution": "cancelled", "consult_start": None}]
    page, seen = tour
    page.route("**/api/v1/requests?size=100", lambda r: r.fulfill(json={"items": [] if asked == "none" else items, "total": 3, "page": 1, "size": 100}))
    details(page, lambda: items)
    start, end = {"before": (back(30), back(8)), "elsewhere": (back(6), back(1))}.get(asked, (None, None))
    planner.plans["상담한"] = {"look": [{"what": "consultation", "from": start and str(start), "to": end and str(end)}], "send": None, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 방학 전에 상담한 내용 다시 볼 수 있을까요?")
    if asked == "none":
        page.get_by_text("지난 상담도, 잡힌 상담도 없어요.").wait_for()
        page.get_by_role("region", name="보내기 전에 확인").wait_for()
        return
    last = f"{back(20).month}월 {back(20).day}일({'월화수목금토일'[back(20).weekday()]}) 15:00"
    page.get_by_text(f"지난 상담은 {last}에 있었어요." if asked == "before" else f"지난 상담은 2건이고, 가장 최근은 {last}이에요.").wait_for()
    main = page.locator("main").inner_text()
    assert "주사위 놀이" in main and ("첫 적응" in main) == (asked != "before") and "잡혀 있어요" not in main and "진행 중인" not in main, main
    assert ("에 한 상담은 없어요." in main) == (asked == "elsewhere") and ("취소한 것" in main) == (asked == "any")
    assert "더 찾을 것" not in main and "나눈 이야기는 여기에서 볼 수 없어요" in main
    assert not page.get_by_role("region", name="보내기 전에 확인").count()
    page.get_by_role("button", name="선생님께 묻기").click()
    page.get_by_role("region", name="보내기 전에 확인").wait_for()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_consultation_card_sends_only_the_mode_the_parent_picked(tour, planner):
    """상담 방식은 보호자가 누른 것만 보낸다. 글에 '화상'이 있어도("화상 말고") 미리 고르지 않고, 안 고르면 대면이라고 알린다"""
    page, seen = tour
    planner.plans["상담"] = {"look": [], "send": {"type": "consultation", "date": None}, "risk_level": "normal"}
    bodies = []
    page.on("request", lambda r: bodies.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/v1/requests") else None)
    for text, pick in (("화상 말고 뵙고 상담하고 싶어요", None), ("화상으로 담임 선생님과 상담하고 싶어요", "화상")):
        page.goto("http://localhost/parent/buddy")
        say(page, f"[TEST] {text}")
        card = page.get_by_role("region", name="보내기 전에 확인")
        card.get_by_text("고르지 않으면 대면으로 신청해요").wait_for()
        modes = card.get_by_role("group", name="상담 방식 고르기").get_by_role("button")
        assert [modes.nth(i).get_attribute("aria-pressed") for i in range(modes.count())] == ["false", "false"]
        if pick:
            modes.filter(has_text=pick).click()
            card.get_by_text("고르지 않으면 대면으로 신청해요").wait_for(state="detached")
        send_button(card).click()
        card.wait_for(state="detached")
    assert [(b["type"], b.get("consult_mode")) for b in bodies] == [("consultation", None), ("consultation", "video")], bodies


@pytest.mark.parametrize("text,send,want", [
    ("[TEST] 오늘 지안이 4시반에 삼촌이 데리러 가요 이름 박민수 처음 가는거에요",
     {"type": "pickup", "care": {"pickup_name": "박민수", "pickup_relation": "삼촌"}}, {"오는 분": "박민수", "관계": "삼촌", "시간": "16:30"}),
    ("[TEST] 해열제 5ml 12시반에 먹여 주세요",
     {"type": "medication", "care": {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "12시반에"}}, {"약": "해열제", "양": "5ml", "시간": "12시반에"}),
])
def test_card_shows_what_the_teacher_will_receive(tour, planner, text, send, want):
    """글에 적은 약 이름·양·오는 분이 확인 카드에 비어 보이던 것. 같은 계획 호출이 글자 그대로 옮긴 값을 미리 채운다"""
    page, seen = tour
    from app.core.parent_ask import kst_today
    planner.plans["[TEST]"] = {"look": [], "send": {**send, "date": kst_today().isoformat()}, "risk_level": "normal"}
    posts = []
    page.on("request", lambda r: posts.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/v1/requests") else None)
    page.clock.set_fixed_time(f"{kst_today()}T09:00:00+09:00")  # 지난 시각이면 화면이 한 번 되물으니 아침으로 맞춘다
    page.goto("http://localhost/parent/buddy")
    say(page, text)
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    assert {k: card.get_by_label(k, exact=True).input_value() for k in want} == want
    send_button(card).click()
    card.wait_for(state="detached")
    keys = {"오는 분": "pickup_name", "관계": "pickup_relation", "시간": f"{send['type']}_time", "약": "medication_name", "양": "medication_dose"}
    assert all(posts[0][keys[k]] == v for k, v in want.items()), posts
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


@pytest.mark.parametrize("text", ["엄마 친구가 5시에 데리러 가요", "엄마 대신 이웃분이 5시에 가요", "엄마는 못 가고 이모가 5시에 가요", "엄마가 못 가서 옆집 분이 5시에 가요"])
def test_registered_guardian_only_when_the_parent_picks_one(tour, planner, text):
    """AI가 관계를 '엄마'로 읽어도 등록된 분으로 보내지 않는다. 등록된 보호자 이름을 눌러야 등록된 분이다(아이를 넘겨주는 일이라 사람이 고른 것만)"""
    page, seen = tour
    from app.core.parent_ask import kst_today
    planner.plans["[TEST]"] = {"look": [], "send": {"type": "pickup", "date": kst_today().isoformat(), "care": {"pickup_relation": "엄마"}}, "risk_level": "normal"}
    posts = []
    page.on("request", lambda r: posts.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/v1/requests") else None)
    for pick in (False, True):
        if pick:
            page.get_by_role("button", name="다른 내용 새로 말하기").click()
            assert page.locator(".bubble.me").count() == 0
        page.goto("http://localhost/parent/buddy")
        say(page, f"[TEST] {text}")
        card = page.get_by_role("region", name="보내기 전에 확인")
        card.get_by_text("등록된 보호자가 오시면 이름을 눌러 주세요").wait_for()
        if pick:
            card.get_by_role("group", name="오는 분 고르기").get_by_role("button").first.click()
            card.get_by_text("등록된 보호자가 오시면 이름을 눌러 주세요").wait_for(state="detached")
            card.get_by_role("group", name="누가 오시나요").get_by_role("button").last.click()  # 글의 '엄마'와 등록된 관계가 달라 누가 오시는지 묻는다
        send = send_button(card)
        send.click()
        if card.get_by_text("벌써 지난 시각이에요").count():
            send.click()
        card.wait_for(state="detached")
    assert "pickup_guardian_id" not in posts[0] and posts[1]["pickup_guardian_id"], posts


def test_edited_text_drops_prefilled_values_it_no_longer_says(tour, planner):
    """카드에서 글을 5ml→3ml로 고치면 처음 글에서 채운 양(5ml)이 남아 선생님께 가던 것. 고친 글에 그대로 없는 값은 빼고, 칸에 직접 쓴 값은 둔다"""
    page, seen = tour
    from app.core.parent_ask import kst_today
    planner.plans["[TEST]"] = {"look": [], "send": {"type": "medication", "date": kst_today().isoformat(), "care": {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "12시반에"}}, "risk_level": "normal"}
    posts = []
    page.on("request", lambda r: posts.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/v1/requests") else None)
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 해열제 5ml 12시반에 먹여 주세요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    card.get_by_label("시간", exact=True).fill("1시")
    card.get_by_label("선생님께 보낼 말").fill("[TEST] 해열제 3ml 12시반에 먹여 주세요")
    assert [card.get_by_label(k, exact=True).input_value() for k in ("약", "양", "시간")] == ["해열제", "", "1시"]
    send_button(card).click()
    card.wait_for(state="detached")
    assert posts[0]["medication_name"] == "해열제" and posts[0]["medication_time"] == "1시" and "medication_dose" not in posts[0], posts
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


@pytest.mark.parametrize("dose", ["2.5ml", "15ml"])
@pytest.mark.parametrize("reread_current", [False, True], ids=["same_blank", "new_dose"])
def test_edited_dose_does_not_keep_the_old_number_inside_it(tour, planner, dose, reread_current):
    """글을 5ml→2.5ml로 고쳐도 '5ml'가 글자 일부로 남아 있어 예전 양이 선생님께 가던 것"""
    page, _ = tour
    planner.plans["[TEST]"] = {"look": [], "send": {"type": "medication", "date": None, "care": {"medication_name": "해열제", "medication_dose": "5ml"}}, "risk_level": "normal"}
    posts = []
    page.on("request", lambda r: posts.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/v1/requests") else None)
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 해열제 5ml 먹여 주세요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    assert card.get_by_label("양", exact=True).input_value() == "5ml"
    card.get_by_label("선생님께 보낼 말").fill(f"[TEST] 해열제 {dose} 먹여 주세요")
    assert card.get_by_label("양", exact=True).input_value() == ""
    if reread_current:
        # 이번에는 AI가 고친 양을 읽는다. 빈 칸→새 양은 실제 카드 변경이므로 먼저 보여야 한다.
        planner.plans["[TEST]"]["send"]["care"]["medication_dose"] = dose
    send_button(card).click()
    if reread_current:
        from playwright.sync_api import expect
        expect(card.get_by_label("양", exact=True)).to_have_value(dose)
        assert not posts, "새 양을 보여 주기 전에 보내면 안 돼요"
        send_button(card).click()
    card.wait_for(state="detached")
    assert posts[0]["medication_name"] == "해열제", posts
    if reread_current:
        assert posts[0]["medication_dose"] == dose, posts
    else:
        assert "medication_dose" not in posts[0], posts  # 옛 5ml만 내면 검증 뒤 계속 빈 칸이라 한 번에 보낸다.


def test_picked_guardian_stays_visible_after_editing_the_text(tour, planner, client, parent):
    """등록된 분을 누른 뒤 글을 고치면 이름 칸은 비는데 등록 보호자 번호만 숨어서 가던 것. 누른 이름은 칸에 남고, 이름을 바꾸면 번호도 빠진다"""
    page, _ = tour
    name = client.get(f"{BASE}/children/{seed.CHILD}/pickup-guardians", headers=parent).json()["items"][0]["display_name"]
    planner.plans["[TEST]"] = {"look": [], "send": {"type": "pickup", "date": None, "care": {"pickup_name": name}}, "risk_level": "normal"}
    posts = []
    page.on("request", lambda r: posts.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/v1/requests") else None)
    for typed in (None, "박민수"):
        if typed:
            page.get_by_role("button", name="다른 내용 새로 말하기").click()
            assert page.locator(".bubble.me").count() == 0
        page.goto("http://localhost/parent/buddy")
        say(page, f"[TEST] {name} 23:59에 데리러 가요")
        card = page.get_by_role("region", name="보내기 전에 확인")
        card.get_by_role("group", name="오는 분 고르기").get_by_role("button", name=name).click()
        card.get_by_label("선생님께 보낼 말").fill("[TEST] 삼촌 박민수가 23:59에 데리러 가요")
        box = card.get_by_label("오는 분", exact=True)
        assert box.input_value() == name
        if typed:
            box.fill(typed)
        send_button(card).click()
        card.wait_for(state="detached")
    assert posts[0]["pickup_name"] == name and posts[0]["pickup_guardian_id"], posts
    assert posts[1]["pickup_name"] == "박민수" and "pickup_guardian_id" not in posts[1], posts


def test_changing_tomorrow_to_today_still_asks_about_a_past_time(tour, planner):
    """'내일'을 '오늘'로 고치면 처음 읽은 날(내일)로 판단해 지난 시각을 되묻지 않던 것"""
    page, _ = tour
    from datetime import timedelta
    from app.core.parent_ask import kst_today
    planner.plans["오늘"] = {"look": [], "send": {"type": "pickup", "date": kst_today().isoformat()}, "risk_level": "normal"}
    planner.plans["데리러"] = {"look": [], "send": {"type": "pickup", "date": (kst_today() + timedelta(days=1)).isoformat()}, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 내일 할머니가 00:01에 데리러 가요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.get_by_label("선생님께 보낼 말").fill("[TEST] 오늘 할머니가 00:01에 데리러 가요")
    send_button(card).click()
    card.get_by_text("글을 읽고 날짜를").wait_for()
    card.get_by_text("벌써 지난 시각이에요").wait_for()  # 되물을 것은 한 번에 모아 묻는다
    send_button(card).click()
    card.wait_for(state="detached")


def test_past_pickup_time_is_asked_once_before_sending(tour, planner):
    """이미 지난 시각("10시에" 11:48)이 아무 말 없이 접수되던 것. 한 번 되묻고, 한 번 더 누르면 그대로 보낸다"""
    page, seen = tour
    from app.core.parent_ask import kst_today
    planner.plans["데리러"] = {"look": [], "send": {"type": "pickup", "date": kst_today().isoformat()}, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 오늘 할머니가 00:01에 데리러 가요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    send_button(card).click()
    card.get_by_text("벌써 지난 시각이에요").wait_for()
    send_button(card).click()
    card.wait_for(state="detached")
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_editing_pickup_time_after_sending_reads_spoken_time(tour, client, parent):
    """보낸 귀가의 '오는 시간'을 "5시 10분이요 차 막혀서"로 고치면 422였던 것. 카드와 같은 읽기로 17:10을 보낸다"""
    from app.mock import seed
    made = client.post(f"{BASE}/requests", headers=parent, json={"client_request_id": "test-buddy-pk-edit", "type": "pickup", "child_id": str(seed.CHILD),
                       "body": "[TEST] 삼촌이 4시반에 데리러 가요", "pickup_relation": "삼촌", "pickup_time": "16:30"})
    assert made.status_code == 202, made.text
    page, seen = tour
    patches = []
    page.on("request", lambda r: patches.append(json.loads(r.post_data)) if r.method == "PATCH" else None)
    page.goto(f"http://localhost/parent/requests/{made.json()['request']['id']}")
    page.get_by_role("button", name="고칠래요").click()
    page.get_by_role("button", name="오는 시간").click()
    box = page.get_by_label("오는 시간 고치기")
    box.fill("5시 10분이요 차 막혀서 좀 늦을듯")
    box.press("Enter")
    page.get_by_text("고쳐서 선생님께 다시 전했어요").wait_for()
    assert patches and patches[0]["pickup_time"] == "17:10", patches
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_returned_medication_stays_on_home_with_the_reason(tour, client, parent, teacher):
    """선생님이 돌려보낸 투약이 홈 투약 칸에서 흔적 없이 사라져 끝난 것처럼 보이던 것. 까닭과 함께 남는다"""
    from app.mock import seed
    made = client.post(f"{BASE}/requests", headers=parent, json={"client_request_id": "test-buddy-med-rej", "type": "medication", "child_id": str(seed.CHILD),
                       "body": "[TEST] 연고 발라 주세요", "medication_name": "[TEST] 연고", "medication_dose": "조금", "medication_time": "낮잠 뒤"})
    rid = made.json()["request"]["id"]
    version = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]["version"]
    done = client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                       json={"decision": "reject", "version": version, "reason_text": "[TEST] 투약의뢰서가 있어야 발라 줄 수 있어요"})
    assert done.status_code == 200, done.text
    page, seen = tour
    page.goto("http://localhost/parent")
    tile = page.locator(".tile", has_text="투약")
    tile.get_by_text("투약의뢰서가 있어야 발라 줄 수 있어요").wait_for()
    assert "오늘 투약 요청이 없어요" not in tile.inner_text()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_returned_medication_does_not_hide_the_one_given_today(tour, client, parent, teacher):
    """돌려보낸 투약이 있으면 같은 날 다시 부탁해 먹인 투약이 홈 투약 칸에서 사라지던 것. 나중에 부탁한 것부터 둘 다 보인다"""
    for name, steps in (("돌려보낸 약", ["reject"]), ("먹인 약", ["confirm", "complete"])):
        rid = client.post(f"{BASE}/requests", headers=parent, json={"client_request_id": f"test-buddy-{steps[0]}", "type": "medication", "child_id": str(seed.CHILD),
                          "body": f"[TEST] {name}", "medication_name": name, "medication_dose": "5ml", "medication_time": "점심 뒤"}).json()["request"]["id"]
        for step in steps:
            version = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]["version"]
            done = client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                               json={"decision": step, "version": version, **({"reason_text": "[TEST] 의뢰서가 필요해요"} if step == "reject" else {})})
            assert done.status_code == 200, done.text
    page, _ = tour
    page.goto("http://localhost/parent")
    lines = page.locator(".tile", has_text="투약").locator(".tile-line")
    lines.get_by_text("[TEST] 의뢰서가 필요해요").wait_for()
    assert [("먹인 약" in t, "돌려보낸 약" in t) for t in lines.all_inner_texts()] == [(True, False), (False, True)], lines.all_inner_texts()


def test_continuing_a_finished_medication_lets_ai_decide_the_kind(tour, planner, client, parent, teacher):
    """먹인 투약에서 '이어서 새로 말하기'로 "취소해 주세요"를 쓰면 새 투약 부탁 카드가 뜨던 것. 앞 종류를 강제하지 않고 계획을 따른다"""
    page, seen = tour
    planner.plans["취소해"] = {"look": [], "send": {"type": "inquiry", "date": None}, "risk_level": "urgent"}
    from uuid import uuid4
    made = client.post(f"{BASE}/requests", headers=parent, json={"client_request_id": str(uuid4()), "child_id": str(seed.CHILD),
                       "type": "medication", "body": "[TEST] 감기약", "medication_name": "감기약", "medication_dose": "5ml", "medication_time": "점심"})
    previous = made.json()["request"]["id"]
    for step in ("confirm", "complete"):
        version = client.get(f"{BASE}/requests/{previous}", headers=teacher).json()["care"]["version"]
        assert client.post(f"{BASE}/requests/{previous}/care-decisions", headers=teacher, json={"decision": step, "version": version}).status_code == 200
    page.goto(f"http://localhost/parent/buddy?type=medication&prev={previous}")
    say(page, "[TEST] 아니 잠깐만요 내일 먹이는 거였는데 벌써 먹였어요?? 취소해주세요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    assert not card.get_by_label("약", exact=True).count(), card.inner_text()
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/requests")) as done:
        card.get_by_role("button", name="보내기", exact=True).click()
    assert done.value.status == 202
    payload = done.value.request.post_data_json
    assert payload["type"] == "inquiry"
    assert payload["previous_request_id"] == previous
    assert planner.sent, "AI 계획을 거치지 않았어요"
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_answer_for_the_first_child_is_dropped_after_switching(tour, planner, client):
    """AI 답을 기다리는 동안 아이를 바꾸면, 늦게 온 첫째의 약 부탁이 둘째 카드로 뜨지 않는다"""
    page, _ = tour
    login = client.post(f"{BASE}/auth/login", json={"login_id": "parent01", "password": seed.DEMO_PASSWORD}).json()
    me = client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {login['access_token']}"}).json()
    second = dict(me["children"][0], id="6a2e8de4-0869-4bff-85e2-bd61d036d18c", display_name="둘째")
    page.route("**/api/v1/me", lambda r: r.fulfill(json=dict(me, children=[*me["children"], second])))
    held = []
    page.route("**/api/v1/parent/ask", lambda r: held.append(r))
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 감기약 5ml 먹여 주세요")
    page.wait_for_timeout(200)
    page.get_by_role("button", name="둘째", exact=True).click()
    assert len(held) == 1
    held[0].fulfill(json={"source": "ai", "look": [], "send": {"type": "medication", "date": None, "care": {"medication_name": "감기약", "medication_dose": "5ml"}}, "risk_level": "normal"})
    page.wait_for_timeout(800)
    assert page.get_by_role("region", name="보내기 전에 확인").count() == 0
    assert "감기약" not in page.locator("main").inner_text()


@pytest.mark.parametrize("edit", [False, True])
def test_edited_card_reads_the_day_again_and_shows_it_before_sending(tour, planner, edit):
    """카드에서 '내일'을 '모레'로 고치면 보내기를 누를 때 다시 읽고, 바뀐 날을 보여 준 뒤 한 번 더 눌러야 보낸다"""
    page, _ = tour
    from datetime import timedelta
    from app.core.parent_ask import kst_today
    tomorrow, after = ((kst_today() + timedelta(days=n)).isoformat() for n in (1, 2))
    planner.plans["모레"] = {"look": [], "send": {"type": "medication", "date": after}, "risk_level": "normal"}
    planner.plans["감기약"] = {"look": [], "send": {"type": "medication", "date": tomorrow}, "risk_level": "normal"}
    bodies = []
    page.on("request", lambda r: bodies.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/v1/requests") else None)
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 내일 감기약 5ml 먹여 주세요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    assert "내일(" in card.inner_text()
    if edit:
        card.locator("textarea").first.fill("[TEST] 모레 감기약 5ml 먹여 주세요")
        send_button(card).click()
        card.get_by_text("글을 읽고 날짜를").wait_for()
        assert not bodies and card.get_by_role("button", name="모레(").get_attribute("aria-pressed") == "true"
    send_button(card).click()
    page.wait_for_function("() => !document.querySelector('[aria-label=\"보내기 전에 확인\"]') || document.querySelector('.err')")
    assert bodies and bodies[0].get("care_date") == (after if edit else tomorrow), bodies


def test_follow_up_sends_the_range_just_shown(tour, planner):
    """이어 묻는 말에 화면이 바로 앞 답에서 보여 준 기간만 실어 보내요(글·기록 내용은 안 감)"""
    page, seen = tour
    planner.plans["지난주 사진"] = {"look": [{"what": "photos", "from": "2026-12-14", "to": "2026-12-20"}], "send": None, "risk_level": "normal"}
    planner.plans["준비물은"] = {"look": [{"what": "supplies", "from": None, "to": None}], "same_time": True, "send": None, "risk_level": "normal"}
    asks = []
    page.on("request", lambda r: asks.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/v1/parent/ask") else None)
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 지난주 사진 보여주세요")
    page.wait_for_function("() => !document.querySelector('[aria-label=\"입력 중\"]')")
    say(page, "[TEST] 준비물은 뭐였어요")
    page.wait_for_function("() => !document.querySelector('[aria-label=\"입력 중\"]')")
    assert [a.get("previous_look") for a in asks] == [[], [{"from": "2026-12-14", "to": "2026-12-20"}]], asks
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_same_day_medication_already_sent_is_told_on_the_card(tour, planner):
    """같은 날 투약을 두 번 부탁해도 카드가 아무 말이 없던 것. 한 줄로 알리고 보내기는 막지 않는다(다른 약일 수 있다)"""
    from datetime import timedelta
    from app.core.parent_ask import kst_today
    page, seen = tour
    today, tomorrow = kst_today().isoformat(), (kst_today() + timedelta(days=1)).isoformat()
    planner.plans["해열제"] = {"look": [], "send": {"type": "medication", "date": today}, "risk_level": "normal"}
    base = {"id": "00000000-0000-4000-8000-0000000000d1", "type": "medication", "title": "[TEST] 감기약", "status": "received", "status_label": "접수됨", "updated_at": f"{today}T00:00:00Z",
            "next_action": None, "hold_until": None, "child_id": str(seed.CHILD), "care_date": today}
    told, fix = "같은 날 투약 요청을 이미 보냈어요.", "보낸 요청에서 고쳐 주세요"
    row = base
    page.route("**/api/v1/requests?size=100", lambda r: r.fulfill(json={"items": [row], "total": 1, "page": 1, "size": 100}))
    details(page, lambda: [row])
    for idx, (change, shown) in enumerate((({}, [True, True]), ({"status": "completed"}, [True, False]), ({"status": "rejected"}, [False, False]), ({"care_date": tomorrow}, [False, False]),
                          ({"type": "pickup"}, [False, False]), ({"child_id": "6a2e8de4-0869-4bff-85e2-bd61d036d18c"}, [False, False]))):
        if idx:
            page.get_by_role("button", name="다른 내용 새로 말하기").click()
            assert page.locator(".bubble.me").count() == 0
        row = {**base, **change}
        with page.expect_response("**/api/v1/requests?size=100"):
            page.goto("http://localhost/parent/buddy")
            say(page, "[TEST] 오늘 해열제 먹여 주세요")
        card = page.get_by_role("region", name="보내기 전에 확인")
        card.wait_for()
        page.wait_for_timeout(300)
        assert [t in card.inner_text() for t in (told, fix)] == shown, (change, card.inner_text())
        if change == {}:
            card.get_by_label("선생님께 보낼 말").fill("[TEST] 내일 해열제 먹여 주세요")
            assert told not in card.inner_text()  # 고친 글의 날은 보내기를 눌러야 읽어 아직 모른다
            card.get_by_label("선생님께 보낼 말").fill("[TEST] 오늘 해열제 먹여 주세요")
            card.get_by_text(told).wait_for()
            send_button(card).click()
            card.wait_for(state="detached")
    page.get_by_role("button", name="다른 내용 새로 말하기").click()
    assert page.locator(".bubble.me").count() == 0
    # 종류를 먼저 골라 아직 글을 읽지 않았으면 같은 날이라고 단정하지 않고 오늘 투약이 있다는 사실만 알린다
    row = base
    today_told = "오늘 투약 요청이 이미 있어요."
    with page.expect_response("**/api/v1/requests?size=100"):
        page.goto("http://localhost/parent/buddy?type=medication&form=1")
    page.get_by_label("선생님께 보낼 말").fill("[TEST] 감기약 먹여 주세요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.get_by_text(today_told).wait_for()
    assert told not in card.inner_text() and fix not in card.inner_text()  # 다른 날 부탁일 수 있어 고치라고 하지 않는다
    planner.plans["감기약"] = {"look": [], "send": {"type": "medication", "date": tomorrow}, "risk_level": "normal"}
    with page.expect_response("**/api/v1/requests?size=100"):
        page.goto("http://localhost/parent/buddy")
        say(page, "[TEST] 내일 감기약 먹여 주세요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    page.wait_for_timeout(300)
    assert told not in card.inner_text() and "오늘 투약" not in card.inner_text(), card.inner_text()  # 내일로 읽은 부탁은 오늘 투약과 비교하지 않는다
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_lost_connection_is_told_and_keeps_the_text(tour, planner):
    """인터넷이 끊겼는데 "글을 다 알아듣지 못했어요"나 기록이 없다는 말이 나오던 것. 연결을 확인하라고 하고, 쓴 글은 입력창에 돌려준다"""
    page, _ = tour
    held = []
    page.route("**/api/v1/parent/ask", lambda r: held.append(r))
    page.goto("http://localhost/parent/buddy")
    said = "[TEST] 오늘 간식 뭐 먹었어요?"
    say(page, said)
    page.wait_for_timeout(200)
    held[0].abort("internetdisconnected")
    page.get_by_text("인터넷 연결을 확인하고 다시 보내 주세요").wait_for()
    assert page.get_by_label("유치온 친구에게 말하기").input_value() == said
    main = page.locator("main").inner_text()
    assert "알아듣지 못했어요" not in main and "없어요" not in main, main
    assert not page.get_by_role("region", name="보내기 전에 확인").count()
    # 서버가 답한 오류는 지금처럼 낱말로 찾고 종류를 고르게 한다
    page.unroute("**/api/v1/parent/ask")
    page.route("**/api/v1/parent/ask", lambda r: r.fulfill(status=500, json={"error": {"code": "INTERNAL"}}))
    chat_send(page).click()
    page.get_by_text("글을 다 알아듣지 못했어요").wait_for()


def test_undated_text_edited_to_tomorrow_is_not_a_past_time(tour, planner):
    """날짜가 없던 글을 '내일'로 고쳐도 "00:01은 벌써 지난 시각"이라고 하던 것. 고친 글의 날을 먼저 읽고 그 날로 판단한다"""
    from datetime import timedelta
    from app.core.parent_ask import kst_today
    page, _ = tour
    planner.plans["내일"] = {"look": [], "send": {"type": "pickup", "date": (kst_today() + timedelta(days=1)).isoformat()}, "risk_level": "normal"}
    planner.plans["데리러"] = {"look": [], "send": {"type": "pickup", "date": None}, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 할머니가 00:01에 데리러 가요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.get_by_label("선생님께 보낼 말").fill("[TEST] 내일 할머니가 00:01에 데리러 가요")
    send_button(card).click()
    card.get_by_text("글을 읽고 날짜를").wait_for()
    send_button(card).click()
    card.wait_for(state="detached")


@pytest.mark.parametrize("kind,source", [("pickup", "look"), ("medication", "remaining"), ("medication", "question"), ("inquiry", "look")])
def test_question_with_a_care_send_keeps_the_card_and_the_original_payload(tour, kind, source):
    """[TEST] 함께 적은 질문을 알리고 하원·투약 카드가 문의 단추로 바뀌지 않아요."""
    from app.core.parent_ask import kst_today
    page, seen = tour
    today = kst_today().isoformat()
    plan = {"source": "ai", "look": [], "remaining": [], "send": {"type": kind, "date": today if kind != "inquiry" else None}, "risk_level": "normal"}
    if source == "question":  # 앱이 찾아 줄 것이 없고 선생님께 묻는 말만 있을 때
        plan["send"]["question"] = True
    else:
        plan[source] = [{"what": "supplies", "from": "2026-12-21", "to": "2026-12-24", **({"reason": "period"} if source == "remaining" else {})}]
    page.route("**/api/v1/parent/ask", lambda r: r.fulfill(json=plan))
    posts = []
    page.on("request", lambda r: posts.append(r.post_data_json) if r.method == "POST" and r.url.endswith("/api/v1/requests") else None)
    page.goto("http://localhost/parent/buddy")
    body = "[TEST] 내일 준비물이 뭐예요? 오늘 16:45에 하원할게요" if kind == "pickup" else "[TEST] 준비물이 뭐예요? 점심에 시럽 3ml 먹여 주세요"
    say(page, body)
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    line = card.get_by_text("글에 적은 질문은 문의로 따로 남겨요", exact=True)
    if kind == "inquiry":
        assert line.count() == 0
        page.get_by_role("button", name="선생님께 묻기", exact=True).wait_for()
    else:
        line.wait_for()
        assert card.locator("dt", has_text="질문").count() == 1
        page.wait_for_timeout(600)
        assert page.get_by_role("button", name="선생님께 묻기", exact=True).count() == 0
        box = card.get_by_label("선생님께 보낼 말")
        box.fill(body + " 고쳤어요")
        assert line.count() == 0
        box.fill(body)
        line.wait_for()
    send_button(card).click()
    if kind == "pickup" and card.get_by_role("alert").count():  # 이미 지난 시각은 한 번 더 확인해요.
        send_button(card).click()
    card.wait_for(state="detached")
    assert len(posts) == 1 and posts[0]["type"] == kind and posts[0]["body"] == body
    assert not seen["console"] and not seen["http"], seen
