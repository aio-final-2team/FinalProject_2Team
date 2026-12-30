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
INBOX = "/teacher/inbox/" + CARD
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
    page.locator(".bbar").wait_for()
    page.get_by_text(LOADING).wait_for(state="hidden")
    return page.locator(".bbar")












def open_check(page):
    """검토 링크를 눌러 그 상담 글로 가고, 글 안의 확인 단추를 돌려준다."""
    settled(page).get_by_role("link").click()
    page.wait_for_url(f"**/teacher/inbox/{CARD}")
    button = page.get_by_role("button", name="확인하고 계속")
    button.wait_for()
    return button
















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






















def test_followup_requires_explicit_selection(web):
    page, start, writes, _ = web
    page.set_default_timeout(30000)
    followup = prepare("consultation", "consult_slots", source=request_source("mock"))
    first = prepare()
    start("teacher", f"/teacher/home?review={first}")
    detail = page.get_by_role("dialog", name="선생님 확인")
    assert "[TEST] 내부 원문" not in detail.inner_text(), "검토 사유로 내부 원문을 노출함"
    detail.get_by_role("button", name="확인하고 계속", exact=True).click()
    detail.get_by_text("확인했어요. 이어서 처리할 수 있어요.", exact=True).wait_for()
    assert not detail.get_by_role("button", name="후속 요청 만들기").count() and len(writes) == 1
    # 다음 확인은 새 주소를 직접 골라 열기 전까지 처리되지 않는다.
    assert not store.state().agent_reviews[followup].get("followup_request_id")
    start("teacher", f"/teacher/home?review={followup}")
    detail.get_by_role("button", name="후속 요청 만들기", exact=True).click()
    detail.get_by_text("후속 요청을 만들었어요.", exact=True).wait_for()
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
