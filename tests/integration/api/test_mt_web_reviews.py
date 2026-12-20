"""[TEST] npm run build 뒤 Playwright Chromium으로 웹과 검토 API를 함께 실행한다."""

import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core import users
from app.mock import seed, store
from app.modules.orchestration.interfaces import HoldCode
from tests.integration.api.test_a_review_api import URL, decide, prepare, request_source

DIST = Path(__file__).resolve().parents[3] / "apps/web/dist"
GENERAL_REASON = "선생님 확인이 필요해요"
PHOTO_REASON = "사진 공개 동의 여부를 확인해 주세요."
GONE = "이미 처리돼서 목록에서 빠졌어요"


@pytest.fixture(scope="module")
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    if not (DIST / "index.html").exists():
        pytest.skip("apps/web 빌드 필요")
    with pw.sync_playwright() as runner:
        chromium = runner.chromium.launch(headless=True)
        yield chromium
        chromium.close()


@pytest.fixture
def web(browser, client):
    page = browser.new_page(viewport={"width": 360, "height": 780}, reduced_motion="reduce")
    page.set_default_timeout(15000)
    writes, reads, telemetry = [], [], []

    def route(r):
        req = r.request
        url = urlsplit(req.url)
        if url.netloc != "localhost":
            return r.abort()
        if req.resource_type == "document":
            return r.fulfill(path=DIST / "index.html")
        if not url.path.startswith("/api/"):
            asset = (DIST / url.path.lstrip("/")).resolve()
            return r.fulfill(path=asset) if asset.is_relative_to(DIST) and asset.is_file() else r.abort()
        if req.method == "POST" and url.path == "/api/v1/telemetry/screens":
            telemetry.append(req.post_data_json)
            return r.fulfill(status=204)
        if req.method != "GET":
            writes.append((req.method, url.path, req.post_data_json))
        if not url.path.startswith(URL):
            return r.fulfill(json={"items": [], "counts": {}, "total": 0})
        if req.method == "GET":
            reads.append(url.query)
        res = client.request(req.method, url.path + "?" + url.query, content=req.post_data,
                             headers={"Authorization": req.headers.get("authorization", ""),
                                      "Content-Type": "application/json"})
        return r.fulfill(status=res.status_code, json=res.json())

    def open_page(role, path=None):
        session = client.post("/api/v1/auth/login", json={"login_id": role + "01", "password": seed.DEMO_PASSWORD})
        assert session.status_code == 200
        data = session.json()
        page.add_init_script(f"sessionStorage.setItem('yuchion.user', JSON.stringify({json.dumps(data['user'])}));"
                             f"sessionStorage.setItem('yuchion.token', {json.dumps(data['access_token'])});")
        page.goto("http://localhost" + (path or f"/{role}/reviews"))
        page.locator("#root > *").first.wait_for()

    page.route("**/*", route)
    yield page, open_page, writes, reads
    page.close()
    assert all(
        isinstance(payload, dict)
        and set(payload) <= {"platform", "route_kind", "failed", "overview"}
        and payload.get("platform") == "web"
        and isinstance(payload.get("route_kind"), list)
        and all(type(code) is int for code in payload["route_kind"])
        and type(payload.get("failed")) is bool
        and type(payload.get("overview")) is bool
        for payload in telemetry
    ), "[TEST] 화면 진입 기록에는 플랫폼·화면 번호·성공 여부만 허용해요"


def assert_review_reason(page, message, *private):
    selected = page.get_by_role("region", name="검토 목록").locator('button[aria-current="true"]')
    for part in (page.get_by_role("article"), selected):
        part.get_by_text(message, exact=True).wait_for()
    screen = page.locator("body").inner_text()
    for value in ("내부 원문", "비공개", *private):
        assert value not in screen


def test_teacher_click_records_only_decision(web, seeded_db, monkeypatch):
    from app.modules.consents import consents

    monkeypatch.setattr(backend, "users", users)
    monkeypatch.setattr(backend, "consents", consents)
    rid = prepare()
    page, open_page, writes, _ = web
    open_page("teacher")
    assert page.get_by_role("heading", name="검토함").is_visible(), "교사 검토함 화면 없음"
    detail = page.get_by_role("article")
    assert_review_reason(page, GENERAL_REASON)
    assert detail.get_by_role("button").all_text_contents() == ["검토 확인", "재점검"]
    assert detail.get_by_role("link").get_attribute("href") == "/teacher/photos"
    detail.get_by_role("button", name="검토 확인").click()
    page.get_by_text(GONE, exact=True).wait_for()
    assert not detail.count() and not page.get_by_role("region", name="검토 목록").count()
    page.reload()
    page.get_by_text("지금 검토할 항목이 없어요", exact=True).wait_for()
    assert writes == [("POST", f"{URL}/{rid}/decisions", {"version": 1, "action": "confirm"})]
    with seeded_db.connect() as conn:
        event, = conn.scalars(text("SELECT detail FROM events WHERE action='checked' AND detail->>'review_id'=:id"),
                              {"id": str(rid)})
        assert event["review_action"] == "confirm" and event["review_version"] == 1
        assert "내부 원문" not in str(event) and "비공개" not in str(event)
        assert not conn.scalar(text("SELECT count(*) FROM events WHERE action IN ('sent','booked','approved')"))


def test_allowed_actions_conflict_and_next(web, client, teacher):
    page, open_page, writes, reads = web
    followup = prepare("consultation", "consult_slots", source=request_source("mock"))
    held = prepare(hold=HoldCode.PHOTO_CONSENT)
    waiting = prepare("medication")
    store.state().agent_reviews[waiting].update(dispatch_status="open", payload={"reason": "[TEST] 대기"})
    open_page("teacher")
    detail = page.get_by_role("article")
    rows = page.get_by_role("region", name="검토 목록")
    assert_review_reason(page, PHOTO_REASON, "H4", "[TEST] 보류", "[TEST] 대기")
    assert page.get_by_role("link", name="검토함", exact=True).get_attribute("href") == "/teacher/reviews"
    rows.get_by_role("button", name="투약 · 추가 확인").click()
    assert_review_reason(page, GENERAL_REASON, "[TEST] 대기")
    assert not detail.get_by_role("button").count()
    assert detail.get_by_role("link").get_attribute("href") == "/teacher/care"
    rows.get_by_role("button", name=PHOTO_REASON).click()
    # 다른 창에서 새 초안을 확인한다. 같은 판의 같은 요청은 서버가 성공으로 재응답한다.
    store.state().agent_reviews[held]["version"] += 1
    assert decide(client, teacher, held, version=2).status_code == 200
    with page.expect_response(f"**/{held}/decisions") as conflict:
        detail.get_by_role("button", name="검토 확인").click()
    assert conflict.value.status == 409
    page.get_by_text("다른 곳에서 바뀌었어요", exact=True).wait_for()
    assert_review_reason(page, PHOTO_REASON, "H4", "[TEST] 보류")
    assert len(reads) >= 2 and detail.get_by_role("button").all_text_contents() == ["재점검"]
    detail.get_by_role("button", name="재점검").click()
    # 동의 보류는 재점검 중에도 남는다. 후속 상담을 교사가 직접 골라야 한다.
    detail.get_by_text("읽기 전용", exact=True).wait_for()
    assert_review_reason(page, PHOTO_REASON, "H4", "[TEST] 보류")
    assert not detail.get_by_role("button").count() and len(writes) == 2
    followup_row = rows.get_by_role("button", name="상담 · 시간 후보")
    followup_row.click()
    assert_review_reason(page, GENERAL_REASON, "상담도 해주세요")
    detail.get_by_role("button", name="후속 요청 만들기", exact=True).click()
    page.get_by_text(GONE, exact=True).wait_for()
    page.get_by_text("목록에서 다음 항목을 골라 주세요.", exact=True).wait_for()
    assert not followup_row.count() and not detail.count()
    assert writes == [
        ("POST", f"{URL}/{held}/decisions", {"version": 1, "action": "confirm"}),
        ("POST", f"{URL}/{held}/decisions", {"version": 3, "action": "recheck"}),
        ("POST", f"{URL}/{followup}/decisions", {"version": 1, "action": "create_followup"}),
    ]
    assert store.state().agent_reviews[followup]["followup_request_id"]
    assert "내부 원문" not in str(writes) and "상담도 해주세요" not in str(writes)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_actionable_note_after_read_only_page_and_lost_access(web):
    page, open_page, writes, reads = web
    rid = prepare("daily_note", "daily_note")
    note = uuid4()
    store.state().agent_reviews[rid]["daily_note_id"] = note
    for _ in range(100):
        waiting = prepare()
        store.state().agent_reviews[waiting]["dispatch_status"] = "open"
    open_page("teacher")
    detail = page.get_by_role("article")
    assert detail.get_by_role("link").get_attribute("href") == f"/teacher/notes/{note}"
    assert len(reads) == 2 and "page=2" in reads[1]
    # 스크롤 중 오른쪽 아래에 고정된 테마 버튼이 목록의 상태를 가리지 않아야 한다.
    badge = page.get_by_text("읽기 전용", exact=True).first.bounding_box()
    toggle = page.get_by_role("button", name="모드로 바꾸기").bounding_box()
    assert badge["x"] + badge["width"] <= toggle["x"]
    page.route("**/staff/reviews?*", lambda r: r.fulfill(status=403, json={"error": {"code": "FORBIDDEN_ROLE"}}))
    page.get_by_role("button", name="다시 불러오기").click()
    page.get_by_text("이 내용은 볼 수 없어요").wait_for()
    assert not detail.count() and not writes
    assert "내부 원문" not in page.locator("body").inner_text()


def test_director_card_link_and_read_only_list(web):
    page, open_page, writes, _ = web
    rid = prepare("inquiry", "director_report", HoldCode.RISK)
    card = uuid4()
    store.state().agent_reviews[rid]["card_id"] = card
    prepare()
    page.set_viewport_size({"width": 1280, "height": 800})
    open_page("director")
    detail = page.get_by_role("article")
    assert_review_reason(page, "요청의 위험도를 확인해 주세요.", "H6", "[TEST] 요지")
    assert page.get_by_role("link", name="검토함", exact=True).get_attribute("href") == "/director/reviews"
    assert detail.get_by_role("link").get_attribute("href") == f"/director/inbox/{card}"
    assert detail.get_by_role("button").all_text_contents() == ["검토 확인", "재점검"]
    page.get_by_role("button", name="활동 사진 · 추가 확인").click()
    assert_review_reason(page, GENERAL_REASON, "H6", "[TEST] 요지")
    assert detail.get_by_text("읽기 전용", exact=True).is_visible()
    assert detail.get_by_role("button").count() == 0 and not writes


@pytest.mark.parametrize("path", ["/teacher/reviews", "/director/reviews"])
def test_parent_cannot_open_reviews(web, path):
    page, open_page, writes, reads = web
    open_page("parent", path)
    page.get_by_text("이 화면은 볼 수 없어요").wait_for()
    assert not reads and not writes
