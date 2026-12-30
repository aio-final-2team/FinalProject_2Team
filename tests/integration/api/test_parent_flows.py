"""[TEST] 보호자가 빌드한 웹에서 요청 대화를 끝까지 누른다: 상담 시간 고르기·맞는 시간 없음·민원 확인·글 더 쓰기. 선생님 쪽은 API로 한다."""

from tests.integration.api.parent_confirm import send_button

import re

import pytest

from tests.integration.api.helpers import BASE, decision
from tests.integration.api.test_cards import create as make_card
from tests.integration.api.test_consultations import book, consultation_backend as consultation_backend, prepare
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour


def writes_of(page):
    seen = []
    page.on("request", lambda r: seen.append((r.method, r.url.split("localhost")[-1].split("?")[0])) if r.method != "GET" else None)
    return seen


def test_consultation_pick_two_times_teacher_books_parent_sees_room(tour, client, parent, teacher, consultation_backend):
    page, seen = tour
    rid, cid, slots = prepare(client, parent, teacher)
    posts = writes_of(page)
    page.goto(f"http://localhost/parent/requests/{rid}")
    page.get_by_text("고를 수 있는 시간이에요. 1~3개 골라 주세요").wait_for()
    chips = page.get_by_role("group", name="후보 시간").get_by_role("button")
    assert chips.count() == 3
    send = page.get_by_role("button", name="이 시간으로 보내기")
    assert send.is_disabled()
    chips.nth(0).click(); chips.nth(1).click()
    assert chips.nth(0).get_attribute("aria-pressed") == "true"
    send.click()
    page.get_by_text("고른 시간을 선생님께 전했어요").wait_for()
    assert ("POST", f"{BASE}/requests/{rid}/slot-choices") in posts
    assert not page.get_by_role("group", name="후보 시간").count()  # 고른 뒤에는 다시 고르는 칸이 없다
    chosen = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    first = next(s for s in chosen if s["status"] == "chosen_by_parent")
    assert book(client, teacher, cid, first).status_code == 200
    page.reload()
    link = page.get_by_role("link", name="확정된 상담")
    link.wait_for()
    link.click()
    page.wait_for_url(f"**/parent/consultations/{rid}/room")
    body = page.locator("body").inner_text()
    assert "대면" in body or "화상" in body
    page.get_by_role("link", name="상담", exact=True).first.click()
    page.wait_for_url("**/parent/consultations")
    page.get_by_text("예정", exact=True).wait_for()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_consultation_no_time_fits_sends_wish(tour, client, parent, teacher, consultation_backend):
    page, seen = tour
    rid, cid, slots = prepare(client, parent, teacher)
    page.goto(f"http://localhost/parent/requests/{rid}")
    page.get_by_text("고를 수 있는 시간이에요. 1~3개 골라 주세요").wait_for()
    page.get_by_role("button", name="맞는 시간이 없어요").click()
    page.get_by_label("원하는 때").fill("[TEST] 다음 주 화요일 오후")
    page.get_by_role("button", name="이때로 알리기").click()
    page.get_by_text("에 알린 때: “[TEST] 다음 주 화요일 오후”").wait_for()
    page.reload()
    page.get_by_text("에 알린 때: “[TEST] 다음 주 화요일 오후”").wait_for()  # 다시 들어와도 남아 있다
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def test_complaint_answer_parent_confirms_and_writes_more(tour, client, parent, teacher, consultation_backend, ai_draft):
    page, seen = tour
    rid, cid = make_card(client, parent, teacher)
    assert decision(client, teacher, cid).status_code == 200
    posts = writes_of(page)
    page.goto(f"http://localhost/parent/requests/{rid}")
    page.get_by_text("답을 보셨나요?").wait_for()
    page.get_by_role("button", name="확인했어요").first.click()
    page.get_by_text("확인했다고 선생님께 알렸어요").wait_for()
    assert ("POST", f"{BASE}/requests/{rid}/confirm") in posts
    assert not page.get_by_role("button", name="확인했어요").count()
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


from tests.integration.api.test_consultation_cancel import cancel_backend as cancel_backend, confirmed, start_now  # noqa: E402


def open_change_sheet(page, rid):
    page.goto(f"http://localhost/parent/consultations/{rid}/room")
    page.get_by_role("button", name="시간 바꾸기·취소").click()
    return page.get_by_role("dialog")


def test_parent_changes_the_time_then_picks_new_slots(tour, client, parent, teacher, consultation_backend):
    """확정된 상담에서 '다른 시간으로 바꾸기'를 누르면 같은 대화에서 새 후보가 온다. 선생님 쪽 상태는 진짜 서버."""
    page, seen = tour
    rid, cid, bid, slots = confirmed(client, parent, teacher)
    posts = writes_of(page)
    sheet = open_change_sheet(page, rid)
    send = sheet.get_by_role("button", name="시간 다시 고르기")
    assert send.is_disabled()  # 이유 5자 미만
    sheet.get_by_label("선생님께 전할 이유").fill("병원")
    assert send.is_disabled()
    sheet.get_by_label("선생님께 전할 이유").fill("[TEST] 아이 병원 예약과 겹쳤어요")
    send.click()
    page.wait_for_url(f"**/parent/requests/{rid}")
    assert ("POST", f"{BASE}/consultations/{bid}/cancel") in posts
    saved = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert saved["consultation"]["cancellations"][-1]["reason"].startswith("[TEST] 아이 병원")
    # 시간을 바꾼 이유와 시각이 대화에 남는다(다시 잡는 동안에도)
    page.get_by_text("상담 시간을 바꾸기로 했어요").wait_for()
    assert page.get_by_text("“[TEST] 아이 병원 예약과 겹쳤어요”").is_visible() and page.get_by_text(re.compile(r"\d\d:\d\d에 바꿈")).is_visible()
    assert not seen["console"], seen["console"]


def test_parent_cancels_the_consultation(tour, client, parent, teacher, consultation_backend):
    page, seen = tour
    rid, cid, bid, slots = confirmed(client, parent, teacher)
    sheet = open_change_sheet(page, rid)
    sheet.get_by_role("radio", name="상담 취소").click()
    sheet.get_by_label("선생님께 전할 이유").fill("[TEST] 이번 달은 어려워졌어요")
    sheet.get_by_role("button", name="상담 취소하기").click()
    page.wait_for_url(f"**/parent/requests/{rid}")
    page.get_by_text("상담을 취소했어요").wait_for()
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["request"]["status"] == "rejected"
    # 취소한 상담의 방 주소는 취소됐다고 말하고 다시 취소 버튼이 없다
    page.goto(f"http://localhost/parent/consultations/{rid}/room")
    page.get_by_text("상담이 취소됐어요").wait_for()
    assert not page.get_by_role("button", name="시간 바꾸기·취소").count()


def test_every_cancellation_is_shown_between_messages_in_time_order(tour, client, parent, teacher, consultation_backend):
    """다시 잡은 뒤 또 취소하면 두 번의 이유가 모두 보인다. 서버 이력은 오래된 순이고 보호자 글과는 따로 온다."""
    page, _ = tour
    rid, *_ = confirmed(client, parent, teacher)
    data = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    period = {"start": "2027-01-05T14:00:00+09:00", "end": "2027-01-05T14:30:00+09:00"}
    row = dict(booking_id=str(rid), period=period, mode="in_person")
    data["request"].update(status="rejected", status_label="취소함")
    data["messages"] = [dict(id=i, sender_type="user", sender_role="parent", body=f"[TEST] 글{i}", created_at=f"2027-01-0{i}T09:00:00+09:00") for i in (1, 3)]
    data["consultation"].update(booking=None, slots=[], cancellations=[
        dict(row, id=1, reason="[TEST] 첫 이유", cancelled_by="teacher", cancelled_at="2027-01-02T09:30:00+09:00", rescheduled=True),
        dict(row, id=2, reason="[TEST] 둘째 이유", cancelled_by="parent", cancelled_at="2027-01-04T10:15:00+09:00", rescheduled=False)])
    page.route(f"**/api/v1/requests/{rid}", lambda r: r.fulfill(json=data))
    page.goto(f"http://localhost/parent/requests/{rid}")
    page.get_by_text("“[TEST] 둘째 이유”").wait_for()
    text = page.locator("body").inner_text()
    order = [text.index(x) for x in ("[TEST] 글1", "선생님이 상담 시간을 바꾸기로 했어요", "[TEST] 첫 이유", "09:30에 바꿈", "[TEST] 글3", "[TEST] 둘째 이유", "10:15에 취소")]
    assert order == sorted(order)
    assert "처리하기 어렵대요" not in text
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_started_consultation_cannot_be_changed_and_screen_says_why(tour, client, parent, teacher, consultation_backend):
    """화면을 연 뒤 상담이 시작돼 버리면 서버가 409로 막고, 화면은 이유를 말하고 닫히지 않는다."""
    page, seen = tour
    rid, cid, bid, slots = confirmed(client, parent, teacher)
    sheet = open_change_sheet(page, rid)
    start_now(consultation_backend, bid)
    sheet.get_by_label("선생님께 전할 이유").fill("[TEST] 급한 일이 생겼어요")
    sheet.get_by_role("button", name="시간 다시 고르기").click()
    sheet.get_by_text("지금은 바꿀 수 없어요").wait_for()
    assert page.url.endswith(f"/room")
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["request"]["status"] == "sent_or_booked"


def test_home_pickup_form_with_empty_text_is_sent_and_teacher_sees_time_and_relation(tour, client, parent, teacher, consultation_backend):
    """홈 [하원 알리기](form=1): 칸만 채우고 보낼 말을 비워도 접수되고, 선생님 케어 화면에 오는 분·관계·시간이 보인다."""
    import json as _json
    from app.core.parent_ask import kst_today
    page, seen = tour
    posts = writes_of(page)
    page.clock.set_fixed_time(f"{kst_today()}T09:00:00+09:00")  # 지난 시각이면 화면이 한 번 되물으니 아침으로 맞춘다
    page.goto("http://localhost/parent/buddy?type=pickup&form=1")
    page.get_by_label("오는 분", exact=True).fill("김미영")
    page.get_by_label("관계", exact=True).fill("이모")
    page.get_by_role("group", name="시간 고르기").get_by_role("button", name="16:30").click()
    assert page.get_by_label("선생님께 보낼 말").input_value() == ""
    # #937: 접수 종류 문구 대신 실제 202 응답과 교사 화면의 저장된 칸을 봐요.
    card = page.get_by_role("region", name="보내기 전에 확인")
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"{BASE}/requests")) as done:
        send_button(card).click()
    assert done.value.status == 202
    card.wait_for(state="detached")
    assert ("POST", f"{BASE}/requests") in posts
    items = client.get(f"{BASE}/care-requests?size=50", headers=teacher).json()["items"]
    mine = next(i for i in items if i["type"] == "pickup" and "김미영" in (i.get("body") or i.get("title") or ""))
    care = client.get(f"{BASE}/requests/{mine['id']}", headers=teacher).json()["care"]
    assert (care["pickup_name"], care["pickup_relation"], care["pickup_time"][:5]) == ("김미영", "이모", "16:30")
    session = client.post(f"{BASE}/auth/login", json={"login_id": "teacher01", "password": "demo1234"}).json()
    # 화면을 열 때마다 보호자 세션을 깔던 init 스크립트 뒤에 선생님 세션을 덮어 깐다
    page.add_init_script(f"sessionStorage.setItem('yuchion.user', JSON.stringify({_json.dumps(session['user'])}));"
                         f"sessionStorage.setItem('yuchion.token', {_json.dumps(session['access_token'])});")
    page.goto("http://localhost/teacher/care")
    page.get_by_text("김미영").first.wait_for()
    shown = page.locator("body").inner_text()
    assert "이모" in shown and "16:30" in shown, shown[:600]


def test_wide_requests_two_panes_pick_reload_and_direct_address(tour, client, parent, teacher, consultation_backend):
    """폭 1024 이상: 요청 목록+대화 두 칸. 고르기·새로고침·알림 주소(/parent/requests/:id) 모두 그 요청 대화를 연다."""
    page, seen = tour
    if page.viewport_size["width"] < 1024:
        pytest.skip("두 칸은 웹 폭에서만")
    first, _ = make_card(client, parent, teacher, body="[TEST] 첫째 민원이에요")
    second, _ = make_card(client, parent, teacher, body="[TEST] 둘째 민원이에요")
    page.goto("http://localhost/parent/requests")
    page.get_by_role("link", name="둘째 민원이에요").first.click()
    page.wait_for_url(f"**/parent/requests?id={second}")
    page.get_by_text("민원으로 선생님께 전했어요").wait_for()
    assert page.get_by_text("[TEST] 둘째 민원이에요").count() >= 2  # 목록 줄 + 대화 말풍선
    page.reload()
    page.get_by_text("민원으로 선생님께 전했어요").wait_for()
    assert page.url.endswith(f"/parent/requests?id={second}")
    page.get_by_role("link", name="첫째 민원이에요").first.click()
    page.wait_for_url(f"**/parent/requests?id={first}")
    page.goto(f"http://localhost/parent/requests/{first}")  # 알림을 눌러 들어온 주소
    page.get_by_text("민원으로 선생님께 전했어요").wait_for()
    assert page.get_by_text("[TEST] 첫째 민원이에요").count() >= 1
    assert not seen["console"], seen["console"]


def test_request_detail_selects_one_time(tour, client, parent, teacher, consultation_backend):
    """현재 상세에서도 공용 대화 부품으로 시간 하나를 골라 그대로 전해요."""
    page, seen = tour
    rid, cid, slots = prepare(client, parent, teacher)
    posts = []

    def slot_choice(request):
        if request.method == "POST" and "/slot-choices" in request.url:
            posts.append((request.url.split("localhost")[-1].split("?")[0], request.post_data_json))

    page.on("request", slot_choice)
    page.goto(f"http://localhost/parent/requests/{rid}")
    page.get_by_text("고를 수 있는 시간이에요. 1~3개 골라 주세요").wait_for()
    page.get_by_role("group", name="후보 시간").get_by_role("button").first.click()
    page.get_by_role("button", name="이 시간으로 보내기").click()
    page.get_by_text("고른 시간을 선생님께 전했어요").wait_for()
    assert posts == [(f"{BASE}/requests/{rid}/slot-choices", {"slot_ids": [slots[0]["id"]]})]
    assert not seen["console"], seen["console"]


from tests.integration.api.test_signup_invites import BIRTH, PASSWORD, child as new_child, invite, invite_backend as invite_backend  # noqa: E402


def test_anon_signup_join_pending_approval_login_consents_home(tour, client, teacher, director, invite_backend, monkeypatch):
    """처음 온 보호자: 휴대폰 가입 → 초대 코드·아이 생년월일 → 담임 승인 대기 → 승인 뒤 로그인 → 필수 동의 → 홈."""
    page, seen = tour
    if invite_backend == "db":  # 가입한 아이가 DB에만 있으니 얼굴 등록 상태도 DB에서 읽는다
        from app import backend
        from app.modules.photos import face_enrollment
        monkeypatch.setattr(backend, "face_enrollment", face_enrollment)
    phone = "010-1111-3333"
    sent = invite(client, teacher, "01011113333", kind="guardian", child_id=new_child(client, director), relation="mother")
    page.goto("http://localhost/login")
    page.get_by_role("link", name="휴대폰 번호로 가입하기").click()
    page.get_by_role("heading", name="휴대폰 번호로 가입해요").wait_for()  # 로그인 칸이 아직 남아 있을 때 채우지 않게
    page.get_by_label("휴대폰 번호").fill(phone)
    page.get_by_role("button", name="인증번호 받기").click()
    note = page.get_by_text("시연 서버라 문자가 가지 않아요")
    note.wait_for()
    code = re.search(r"\d{6}", note.inner_text()).group(0)
    page.get_by_label("인증번호").fill(code)
    page.get_by_role("button", name="확인", exact=True).click()
    page.get_by_label("이름").fill("[TEST] 새 보호자")
    page.get_by_label(re.compile(r"^비밀번호(?! 확인)")).fill(PASSWORD)
    page.get_by_label("비밀번호 확인").fill(PASSWORD)
    page.get_by_role("button", name="가입하기").click()
    page.get_by_text("어떻게 들어올까요").wait_for()
    page.get_by_role("link", name="학부모예요").click()
    page.get_by_label("초대 코드").fill(sent["dev_code"])
    page.get_by_label("아이 생년월일").fill(BIRTH)
    page.get_by_role("button", name="들어가기").click()
    page.get_by_text("요청을 보냈어요").wait_for()
    page.get_by_role("button", name="확인", exact=True).click()
    page.get_by_text("담임 선생님이 확인하면 들어올 수 있어요").wait_for()
    # 담임이 승인한다
    pending = client.get(f"{BASE}/join-requests", headers=teacher).json()["items"]
    assert len(pending) == 1
    assert client.post(f"{BASE}/join-requests/{pending[0]['id']}/approve", headers=teacher).status_code == 200
    page.get_by_role("button", name="로그아웃").click()
    for label, value in ((re.compile("^아이디"), phone), ("비밀번호", PASSWORD)):  # 시연 빌드는 빈 칸에 처음 닿으면 시연 값을 깔아 두니 한 번 더 채운다
        field = page.get_by_label(label)
        field.fill(value)
        field.fill(value)
    assert page.get_by_label(re.compile("^아이디")).input_value() == phone
    page.get_by_role("button", name="로그인", exact=True).click()
    page.wait_for_url("**/consents/agree")
    page.get_by_role("button", name="모두 동의합니다").click()
    for box in page.get_by_role("button", name=re.compile("직접 선택")).all():
        box.click()
    page.get_by_role("button", name="동의하고 시작하기").click()
    page.wait_for_url("**/parent/children/*/face-enrollment")  # 얼굴 찾기에 동의하면 바로 아이 얼굴 등록으로(12/24)
    page.goto("http://localhost/parent/home")
    page.get_by_role("heading", name=re.compile("의 오늘")).wait_for()
    if invite_backend == "mock":  # 가입·초대 자료만 DB인 조합은 홈의 반 앨범·버스를 모의 쪽이 읽어 새 아이를 몰라 404·403이 나는 시험 조합 탓이다
        assert not seen["console"], seen["console"]


def test_director_hides_a_parent_post_in_org_feed(tour, client, parent):
    """원장이 원 소식에서 학부모 글을 숨기면 확인을 거쳐 사라지고, 서버에서도 안 보인다."""
    from tests.integration.api.test_feed import ORG, post as feed_post
    page, seen = tour
    made = feed_post(client, parent, root=ORG, body="[TEST] 숨길 원 소식")
    page.goto("http://localhost/director/feed")
    page.get_by_text("[TEST] 숨길 원 소식").wait_for()
    page.get_by_role("button", name="숨기기").first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="숨기기").click()
    page.get_by_text("글을 숨겼어요").wait_for()
    page.get_by_text("[TEST] 숨길 원 소식").wait_for(state="detached")
    assert client.get(f"{BASE}/posts/{made['id']}", headers=parent).status_code == 404
    assert not seen["console"] or all("404" in c for c in seen["console"]), seen["console"]


def test_director_sends_teacher_and_guardian_invites_and_revokes_one(tour, client):
    """원장 초대 보내기: 선생님·보호자 초대가 나가고 코드가 보이며, 보낸 초대 목록에서 취소된다."""
    page, seen = tour
    page.goto("http://localhost/director/invites")
    page.get_by_role("heading", name="초대 보내기").wait_for()
    page.get_by_label("받는 사람 휴대폰 번호").fill("010-2222-4444")
    page.get_by_role("button", name="초대 보내기").click()
    page.get_by_text("초대 코드는").wait_for()
    assert page.get_by_text("010-2222-4444").count() >= 1
    page.get_by_role("button", name="보호자", exact=True).click()
    page.get_by_label("받는 사람 휴대폰 번호").fill("010-2222-5555")
    select = page.locator("select").first
    options = select.locator("option")
    assert options.count() > 1, ("보호자 초대에 고를 아이가 없어요", page.locator("body").inner_text()[:300])
    select.select_option(index=1)
    page.get_by_role("button", name="초대 보내기").click()
    page.get_by_text("010-2222-5555").first.wait_for()
    page.get_by_role("button", name="취소").first.click()
    assert not seen["console"], seen["console"]


def test_director_setup_makes_a_class_and_adds_a_child(tour, client, director, invite_backend):
    """원 준비: 반 만들기 → 반을 열어 아이 넣기. 서버에도 반·아이가 생긴다."""
    page, seen = tour
    page.goto("http://localhost/director/setup")
    page.get_by_role("heading", name="반 만들기").wait_for()
    page.get_by_label("반 이름").fill("[TEST] 새싹반")
    page.get_by_role("button", name="반 만들기", exact=True).click()
    page.get_by_text("반을 만들었어요").wait_for()
    card = page.get_by_role("button", name=re.compile("새싹반"))
    card.wait_for()
    if card.get_attribute("aria-expanded") != "true":
        card.click()
    page.get_by_label("아이 이름").fill("[TEST] 새아이")
    page.get_by_label("생년월일").fill("2022-05-06")
    page.get_by_role("button", name="아이 넣기").click()
    page.get_by_text("아이를 넣었어요").wait_for()
    page.get_by_text("[TEST] 새아이").first.wait_for()
    if invite_backend == "mock":  # 반·아이 만들기만 DB인 조합은 아이 명단을 모의 쪽이 읽어 새 반을 몰라 404가 나는 시험 조합 탓이다
        assert not seen["console"], seen["console"]
