"""[TEST] 빌드한 웹에 같은 반의 두 상담과 조회 중 바뀌는 API 응답을 준다."""

from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from app.mock import seed, store
from tests.integration.api.test_a_review_api import prepare, request_source
from tests.integration.api.test_mt_rvw_consult import capture
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

CARD, OTHER = str(uuid4()), str(uuid4())
RID, SECOND = str(uuid4()), str(uuid4())
INBOX = "/teacher/old/inbox/" + CARD
READ = "**/staff/reviews?*"
WRITE = "**/staff/reviews/*/decisions"
REASON = "AI 판단이 확실하지 않아 선생님 확인이 필요해요"
WAIT = "학부모가 시간을 고르면 확정할 수 있어요"
GONE = "이미 처리돼서 목록에서 빠졌어요"
LOADING = "검토 상태를 확인하고 있어요"
RELOAD = "검토 상태 다시 불러오기"


def review(rid=RID, card=CARD, reason="H6 · uncertain", *, readonly=False, codes=("H6",), risk="uncertain"):
    return dict(id=rid, version=1, kind="consult_slots", reason=reason, hold_codes=list(codes), risk_level=risk,
                target=dict(card_id=card, work_type="consultation", source_kind="request", source_id=str(uuid4())),
                allowed_actions=[] if readonly else ["confirm", "recheck"])


def result(rows, page=1, size=100, total=None):
    return dict(page=page, size=size, total=len(rows) if total is None else total, items=rows)


@pytest.fixture
def scene(web):
    page, open_page, writes, _ = web
    page.set_default_timeout(30000)
    page.set_viewport_size({"width": 1280, "height": 844})
    reviews, reads = [], []
    card = dict(id=CARD, kind="consult_slots", version=1, status="pending",
                title="[TEST] 상담 신청", classroom=dict(id=str(seed.CLASS_STAR), name="별반"),
                request_type="consultation", risk_level="uncertain", parent_choice_count=1,
                assignee=dict(id=str(seed.TEACHER), display_name="담당 교사"))
    at = "2026-12-18T15:00:00+09:00"
    data = dict(card=dict(card, summary=card["title"], draft={"risk_reason": "[TEST] 판단 근거"}),
                request=dict(id=str(uuid4()), type="consultation", status="awaiting_review", risk_level="uncertain",
                             body="[TEST] 신청 원문", created_at=at),
                evidence=[], warnings=[], parent_choices=[dict(slot_id=10, period=dict(start=at))],
                messages=[dict(id=1, sender_type="user", sender_role="parent", body="[TEST] 신청 원문", created_at=at)],
                timeline=[dict(action="assigned", created_at=at, detail=dict(dispatch_id=str(uuid4())))])
    hold = str(uuid4())
    data["timeline"].extend([
        dict(action="held", created_at=at, detail=dict(code="H6", hold_id=hold)),
        dict(action="resumed", created_at=at, detail=dict(hold_id=hold)),
    ])
    del data["card"]["assignee"]  # 실제 상세에는 없고 카드 목록에만 있다.

    def listing(route):
        query = parse_qs(urlsplit(route.request.url).query)
        items = [card] if query.get("filter", ["uncertain"])[0] == "uncertain" else []
        if "assignee" in query and card["assignee"]["id"] != str(seed.TEACHER):
            items = []
        route.fulfill(json=dict(result(items), counts={}, type_counts={}))

    def get_reviews(route):
        reads.append(route.request.url)
        route.fulfill(json=result(reviews))

    def post(route):
        req = route.request
        writes.append((req.url, req.headers.get("idempotency-key"), req.post_data_json))
        reviews.pop(0)
        route.fulfill(json=dict(id=RID, version=2, action="confirm"))

    page.route("**/cards?*", listing)
    page.route(f"**/cards/{CARD}", lambda r: r.fulfill(json=data))
    page.route(f"**/cards/{CARD}/stream", lambda r: r.fulfill(status=204))
    page.route(READ, get_reviews)
    page.route(WRITE, post)
    yield page, open_page, reviews, card, data, reads, writes
    assert "신청 원문" not in str(writes) and "판단 근거" not in str(writes)


def settled(page):
    page.locator("article [data-bottom-bar]").wait_for()
    page.get_by_text(LOADING).wait_for(state="hidden")
    return page.locator("article [data-bottom-bar]")


def test_judgement_keeps_reason_and_badge(scene):
    page, start, *_ = scene
    start("teacher", INBOX)
    settled(page)
    detail = page.get_by_role("article")
    assert "[TEST] 판단 근거" in detail.inner_text(), "판단 근거가 사라짐"
    assert detail.get_by_text("확인 필요", exact=True).is_visible()
    assert not detail.get_by_text("일반으로", exact=True).count()
    assert "다시 분류" not in detail.inner_text()


def test_legacy_judgement_ignores_reviews(scene):
    page, start, reviews, _, data, *_ = scene
    data["timeline"].clear()
    reviews.append(review())  # 메뉴 숫자는 검토 목록을 읽지만, 옛 카드의 버튼은 그 목록에 막히지 않는다.
    start("teacher", INBOX)
    assert settled(page).get_by_role("button").all_text_contents() == ["일반으로", "긴급으로"]


def test_booked_with_parent_confirmation_cannot_be_booked_again(scene):
    page, start, _, _, data, *_ = scene
    data["request"].update(status="sent_or_booked", parent_confirmed_at="2026-12-18T16:00:00+09:00")
    data["card"]["status"] = "done"
    start("teacher", INBOX)
    page.get_by_role("article").wait_for()
    page.get_by_text(LOADING).wait_for(state="hidden")
    assert not page.get_by_role("button", name="확정하기").count(), "예약 완료 후 확정 버튼이 다시 열림"
    assert not page.get_by_role("button", name="상담 거절").count()


@pytest.mark.parametrize("via_review", [False, True])
def test_before_parent_choice(scene, via_review):
    page, start, reviews, card, data, *_ = scene
    data["request"]["status"] = "needs_info"
    data["parent_choices"].clear()
    card["parent_choice_count"] = 0
    if via_review:
        reviews.append(review())
        start("teacher")
        page.get_by_role("button", name="검토 확인").click()
        page.get_by_text("검토를 확인했어요", exact=True).wait_for()
        page.get_by_role("link", name="상담 시간 확인하기").wait_for()
        page.get_by_text(WAIT, exact=False).wait_for()
        assert WAIT in page.locator("body").inner_text(), "선택 전에 예약을 확정하라고 안내함"
        page.get_by_role("link", name="상담 시간 확인하기").click()
        page.get_by_text("보호자가 시간을 고르면 여기에서 확정할 수 있어요", exact=True).wait_for()
        assert not page.get_by_role("button", name="이 시간으로 확정").count(), "선택 전에 확정 버튼이 열림"
        return
    else:
        start("teacher", INBOX)
    bar = settled(page)
    assert WAIT in bar.inner_text() and not bar.get_by_role("button").count(), "선택 전에 거절 버튼이 열림"
    assert not page.get_by_role("textbox").count()


@pytest.mark.parametrize("width", [390, 1280])
def test_read_only_consultation(scene, width):
    page, start, reviews, card, *_ = scene
    card.update(child_name="하늘", requester_name="하늘이 보호자", title="12/18 상담 희망", request_id=None)
    page.set_viewport_size({"width": width, "height": 844})
    reviews.append(review(readonly=True))
    start("teacher")
    detail = page.get_by_role("article")
    detail.wait_for()
    assert not detail.get_by_role("button").count()
    start("teacher", INBOX)
    bar = settled(page)
    assert "다른 담당자 확인을 기다리고 있어요" in bar.inner_text(), "읽기 전용 상담에서 검토함으로 왕복함"
    assert not bar.get_by_role("link").count() and not bar.get_by_role("button").count()
    page.go_back()
    detail.wait_for()
    assert detail.get_by_role("heading").inner_text() == "하늘 · 하늘이 보호자 — 12/18 상담 희망"
    assert "신청 원문" not in page.locator("body").inner_text() and "재점검" not in detail.inner_text()
    capture(page, "5-readonly")


def open_check(page):
    """검토 링크를 눌러 그 상담 글로 가고, 글 안의 확인 단추를 돌려준다."""
    settled(page).get_by_role("link").click()
    page.wait_for_url(f"**/teacher/inbox/{CARD}")
    button = page.get_by_role("button", name="확인하고 계속")
    button.wait_for()
    return button


def test_review_link_opens_that_consultation(scene):
    page, start, reviews, *_, writes = scene
    reviews.extend([review(SECOND, OTHER), review()])
    start("teacher", INBOX)
    button = open_check(page)
    assert not writes and not page.get_by_role("button", name="이 시간으로 확정").count()
    with page.expect_response(WRITE):
        button.click()
    assert len(writes) == 1 and f"/{RID}/" in writes[0][0], "다른 상담의 확인을 보냄"


def test_target_gone_before_return(scene):
    page, start, reviews, *_ = scene
    reviews.extend([review(SECOND, OTHER), review()])
    start("teacher", INBOX)
    link = settled(page).get_by_role("link")
    reviews.pop()
    link.click()
    page.wait_for_url("**/teacher/home")
    summary = page.get_by_role("region", name="AI 현황")
    summary.wait_for()
    page.get_by_text("할 일을 살펴보고 있어요.").wait_for(state="hidden")
    assert not summary.get_by_text("상담 시간", exact=False).count(), "이미 처리된 검토가 목록에 남음"
    assert not page.get_by_role("dialog").count(), "다른 상담이 저절로 열림"


@pytest.mark.parametrize("width", [390, 1280])
def test_conflict_does_not_select_another_card(scene, width):
    page, start, reviews, _, _, reads, writes = scene
    page.set_viewport_size({"width": width, "height": 844})
    reviews.extend([review(), review(SECOND, OTHER)])

    def conflict(route):
        writes.append(route.request.url)
        reviews.pop(0)
        route.fulfill(status=409, json={"error": {"code": "CARD_VERSION_CONFLICT"}})

    page.route(WRITE, conflict)
    start("teacher")
    page.get_by_role("button", name="검토 확인").click()
    page.get_by_role("alert").wait_for()
    assert len(reads) >= 2 and len(writes) == 1
    assert GONE in page.locator("body").inner_text(), "409 뒤 다음 상담이 자동으로 열림"
    assert not page.get_by_role("article").count()
    page.get_by_role("region", name="검토 목록").get_by_text(f"상담 시간 확인 · 카드 {OTHER[:8]}", exact=True).wait_for()
    capture(page, "4-conflict")
    page.get_by_role("region", name="검토 목록").get_by_role("button").click()
    assert OTHER in page.get_by_role("article").get_by_role("link").get_attribute("href")
    assert len(writes) == 1


def test_consultation_links_and_title(scene):
    page, start, reviews, *_ = scene
    reviews.extend([review(), review(SECOND, OTHER)])
    start("teacher")
    detail = page.get_by_role("article")
    link = detail.get_by_role("link")
    assert link.get_attribute("href") == f"/teacher/inbox/{CARD}?filter=judge", "판단 필요 필터 없는 검토 원본 링크"
    title = detail.get_by_role("heading").inner_text()
    page.get_by_role("region", name="검토 목록").get_by_role("button").last.click()
    assert title != detail.get_by_role("heading").inner_text() and OTHER in link.get_attribute("href")


@pytest.mark.parametrize(("reason", "codes", "label"), [
    ("H6 · uncertain", ["H6"], REASON), ("H4 · 사진 공개 동의 확인 필요", ["H4"], "사진 공개 동의"),
    ("[TEST] H5 검사 통과 후 멈춤", ["H2"], "AI가 작업을 마치지 못했어요"),
    ("H99 · [TEST] 내부 값", ["H99"], "선생님 확인이 필요해요"), ("[TEST] 임의 값", [], "선생님 확인이 필요해요"),
])
def test_review_reason_table(scene, reason, codes, label):
    page, start, reviews, *_ = scene
    reviews.append(review(reason=reason, codes=codes))
    start("teacher")
    for part in (page.get_by_role("article"), page.get_by_role("region", name="검토 목록")):
        message = part.inner_text()
        assert reason not in message and label in message, "사유 코드 또는 알 수 없는 값을 그대로 표시함"


def test_consultation_uses_inbox_terms(scene):
    page, start, reviews, *_ = scene
    reviews.append(review())
    start("teacher")
    message = page.get_by_role("article").inner_text()
    assert "학부모" in message and "보호자" not in message, "상담에서 학부모 호칭이 다름"


@pytest.mark.parametrize("event", ["session-expired", "session-refreshed"])
def test_toast_cleared_on_account_change(scene, event):
    page, start, reviews, *_ = scene
    reviews.append(review())
    start("teacher")
    page.get_by_role("button", name="검토 확인").click()
    toast = page.get_by_text("검토를 확인했어요", exact=True)
    toast.wait_for()
    page.evaluate("""event => {
        const user = JSON.parse(sessionStorage.getItem('yuchion.user'));
        window.dispatchEvent(new CustomEvent('yuchion:'+event,
          {detail:{user:{...user, id:'new-teacher'}, access_token:'[TEST]'}}))
    }""", event)
    page.wait_for_function("""() => {
        const user = JSON.parse(sessionStorage.getItem('yuchion.user'));
        return !user || user.id === 'new-teacher'
    }""")
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert not toast.count(), "이전 사용자 알림이 남음"


def test_closing_toast_keeps_the_next_one(scene):
    """앞 알림이 닫히는 순간 시간을 확정해도 확정 알림이 보인다."""
    page, start, reviews, *_ = scene
    reviews.append(review())
    # 확정 응답을 붙잡아 두었다가 앞 알림(3초)이 닫히기 직전에 준다.
    page.add_init_script("""const real = window.fetch;
        window.fetch = (url, init) => !String(url.url ?? url).endsWith('/bookings') ? real(url, init)
          : new Promise(done => window.release = () => done(Response.json({})));
        new MutationObserver(() => { if (!window.toastAt && document.body?.innerText.includes('확인했어요. 이어서'))
          window.toastAt = performance.now(); }).observe(document, {childList: true, subtree: true});""")
    start("teacher", f"/teacher/inbox/{CARD}")
    page.get_by_role("button", name="확인하고 계속").click()
    page.get_by_role("button", name="이 시간으로 확정").click()
    page.wait_for_function("window.release && performance.now() - window.toastAt > 2850")
    page.evaluate("window.release()")
    page.get_by_text("상담 시간을 확정했어요", exact=True).wait_for()


def test_idempotency_key_after_lost_response(scene):
    page, start, reviews, _, _, _, writes = scene
    reviews.append(review())

    def lost(route):
        writes.append(route.request.headers.get("idempotency-key"))
        route.abort()

    page.route(WRITE, lost)
    start("teacher")
    for action in ["검토 확인", "검토 확인", "재점검"]:
        with page.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/decisions")) as failed:
            page.get_by_role("button", name=action).click()
        assert failed.value.url.endswith("/decisions")
        page.get_by_role("alert").wait_for()
    assert writes[0] and writes[0] == writes[1] != writes[2], "재시도마다 멱등키가 바뀜"


@pytest.mark.parametrize("case", ["shift", "twice", "zero", "short", "duplicate", "limit"])
def test_paginated_list_never_unlocks_on_uncertainty(scene, case):
    page, start, _, _, _, reads, _ = scene
    before = [review(str(uuid4()), OTHER) for _ in range(100)]
    after = before[1:] + [review()]

    def paginated(route):
        number = int(parse_qs(urlsplit(route.request.url).query)["page"][0])
        reads.append(number)
        if case == "zero":
            response = result([], size=0, total=1)
        elif case == "short":
            response = result(before[:1], total=2)
        elif case == "limit":
            response = result(before, total=10001)
        elif case == "duplicate":
            response = result([before[0]] * 2)
        elif number == 2:
            response = result([], page=2, total=100)
        elif case == "shift" and reads.count(1) > 2:  # 메뉴 숫자와 카드가 한 번씩 읽은 뒤
            response = result(after)
        else:
            response = result(before, total=101)
        route.fulfill(json=response)

    page.route(READ, paginated)
    start("teacher", INBOX)
    bar = settled(page)
    assert not bar.get_by_role("button", name="확정하기").count(), "불완전한 검토 목록에서 확정이 열림"
    if case == "shift":
        assert 2 in reads and bar.get_by_role("link").count() == 1
    else:
        assert bar.get_by_role("button", name=RELOAD).count()
        assert set(reads) == ({1, 2} if case == "twice" else {1})


def test_webview_without_abort_any(scene):
    page, start, reviews, *_ = scene
    reviews.append(review())
    page.add_init_script("delete AbortSignal.any")
    start("teacher", INBOX)
    assert settled(page).get_by_role("link").count(), "AbortSignal.any 미지원 환경에서 검토 조회 실패"


def test_reloading_after_error_shows_progress(scene):
    page, start, *_ = scene
    page.route(READ, lambda r: r.fulfill(status=503, json={}))
    start("teacher", INBOX)
    button = page.get_by_role("button", name=RELOAD)
    button.wait_for()
    pending = []
    page.route(READ, lambda r: pending.append(r))
    with page.expect_request(READ):
        button.click()
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert page.get_by_text(LOADING).is_visible() and not button.count(), "다시 불러오는 중에도 오류 버튼이 남음"
    pending[0].fulfill(json=result([]))
    page.get_by_role("button", name="확정하기").wait_for()


def test_focus_rechecks_review_and_closes_open_sheet(scene):
    page, start, reviews, _, _, reads, _ = scene
    start("teacher", INBOX)
    settled(page).get_by_role("button", name="상담 거절").click()
    dialog = page.get_by_role("dialog")
    dialog.wait_for()
    reviews.append(review(readonly=True))
    with page.expect_response(READ):
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    assert len(reads) >= 2, "포커스 복귀 때 검토 상태를 갱신하지 않음"
    dialog.wait_for(state="hidden")
    assert "다른 담당자 확인을 기다리고 있어요" in settled(page).inner_text()


def test_missing_after_lost_response_requires_manual_choice(scene):
    page, start, reviews, _, _, _, writes = scene
    reviews.extend([review(), review(SECOND, OTHER)])

    def drop(route):
        writes.append(route.request.url)
        reviews.pop(0)
        route.abort()

    page.route(WRITE, drop)
    start("teacher")
    page.get_by_role("button", name="검토 확인").click()
    page.get_by_role("alert").wait_for()
    assert GONE in page.locator("body").inner_text() and not page.get_by_role("article").count(), "응답 유실 뒤 자동 전환"
    assert len(writes) == 1


def test_stale_card_version_does_not_enable_decisions(scene):
    page, start, _, card, *_ = scene
    card["version"] += 1
    start("teacher", INBOX)
    assert not settled(page).get_by_role("button", name="상담 거절").count(), "오래된 카드로 거절 가능"


def test_more_than_one_hold_prefers_actionable_consultation(scene):
    page, start, reviews, *_ = scene
    reviews.extend([review(SECOND, CARD, readonly=True), review()])
    start("teacher", INBOX)
    open_check(page)  # 읽기 전용 항목이 먼저 와도 처리할 수 있는 확인을 보인다


@pytest.mark.parametrize("missing", ["held", "resumed", "wrong_hold"])
def test_missing_release_does_not_unlock(scene, missing):
    page, start, _, _, data, *_ = scene
    if missing == "wrong_hold":
        data["timeline"][-1]["detail"]["hold_id"] = str(uuid4())
    else:
        data["timeline"] = [e for e in data["timeline"] if e["action"] != missing]
    start("teacher", INBOX)
    assert not settled(page).get_by_role("button", name="확정하기").count(), "해제 이력이 없는데 예약 가능"


def test_time_hold_does_not_bypass_missing_release(scene):
    page, start, _, _, data, *_ = scene
    data["request"]["status"] = data["card"]["status"] = "on_hold"
    data["timeline"].pop()
    start("teacher", INBOX)
    bar = settled(page)
    assert not bar.get_by_role("button", name="재개하기").count(), "검토 해제 확인 전에 기한 보류 재개 가능"
    assert bar.get_by_role("button", name=RELOAD).count()


def test_followup_requires_explicit_selection(web):
    page, start, writes, _ = web
    page.set_default_timeout(30000)
    followup = prepare("consultation", "consult_slots", source=request_source("mock"))
    first = prepare()
    start("teacher")
    detail = page.get_by_role("article")
    assert "[TEST] 내부 원문" not in detail.inner_text(), "검토 사유로 내부 원문을 노출함"
    detail.get_by_role("button", name="검토 확인").click()
    page.get_by_text(GONE).wait_for()
    assert not detail.count() and len(writes) == 1
    page.get_by_role("region", name="검토 목록").get_by_role("button").click()
    detail.get_by_role("button", name="후속 요청 만들기").click()
    page.get_by_text(GONE).wait_for()
    assert [path.split("/")[-2] for _, path, _ in writes] == [str(first), str(followup)]
    assert store.state().agent_reviews[followup]["followup_request_id"]
    assert "내부 원문" not in str(writes) and "상담도 해주세요" not in str(writes)


@pytest.mark.parametrize(("case", "message"), [
    ("reassigned", "지금 담당인 선생님만 시간을 확정할 수 있어요. 담당은 원장님이 바꿀 수 있어요."),
    ("on_hold", "보류한 글이에요. 다시 볼 날이 되면 선생님 차례로 다시 올라와요."),
])
def test_new_thread_hides_blocked_booking(scene, case, message):
    page, start, _, card, data, *_, writes = scene
    if case == "reassigned":
        card["assignee"]["id"] = str(seed.TEACHER_OTHER)
    else:
        card["status"] = data["card"]["status"] = data["request"]["status"] = "on_hold"
    start("teacher", f"/teacher/inbox/{CARD}")
    page.get_by_text(message, exact=True).wait_for()
    assert not page.get_by_role("button", name="이 시간으로 확정").count() and not writes


def test_new_thread_waits_for_other_reviewer(scene):
    page, start, reviews, *_, writes = scene
    reviews.append(review(readonly=True))
    start("teacher", f"/teacher/inbox/{CARD}")
    page.get_by_text("다른 담당자의 확인을 기다리고 있어요. 끝나면 시간을 확정할 수 있어요.", exact=True).wait_for()
    assert not page.get_by_role("button", name="이 시간으로 확정").count()
    assert not page.get_by_role("button", name="확인하고 계속").count() and not writes
