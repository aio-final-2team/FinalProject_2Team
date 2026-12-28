"""[TEST] 선생님 화면 #732에 새로 들어온 행동(먼저 정할 글·보류·마무리·정정 후보·앱 알림 띠·통학버스)이
서버가 받는 상태에서만 열리고, 막히면 이유를 알리고 새로 불러오는지 본다."""

import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from app import backend
from app.mock import seed, store
from tests.integration.api.helpers import create
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_qa24_talk_screens import AT, CARD, card

UNSEEN = re.compile(r"\b(uncertain|on_hold|awaiting_review|INVALID_TRANSITION|CARD_VERSION_CONFLICT)\b")


@pytest.fixture(params=[390, 1280])
def screen(request, web, monkeypatch):
    """정해 준 카드 응답으로 글 화면을 연다."""
    monkeypatch.setattr(backend, "users", store)
    page, open_page, *_ = web
    page.set_viewport_size({"width": request.param, "height": 844})

    def show(data, path=f"/teacher/inbox/{CARD}"):
        page.route(re.compile(rf"/api/v1/cards/{CARD}$"), lambda r: r.fulfill(json=data))
        open_page("teacher", path)
        return page

    return show


@pytest.fixture(params=[390, 1280])
def live(request, web, client, monkeypatch):
    """모든 API를 모의 서버에 그대로 보낸다."""
    monkeypatch.setattr(backend, "users", store)
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": request.param, "height": 844})

    def forward(route):
        req = route.request
        path = urlsplit(req.url).path
        if path.endswith("/stream") or path == "/api/v1/telemetry/screens":
            return route.fulfill(status=204)
        if req.method != "GET":
            writes.append((req.method, path, req.post_data_json))
        res = client.request(req.method, req.url.split("localhost", 1)[1], content=req.post_data, headers={
            "Authorization": req.headers.get("authorization", ""), "Content-Type": "application/json"})
        return route.fulfill(status=res.status_code, body=res.content, headers={"content-type": res.headers.get("content-type", "application/json")})

    page.route("http://localhost/api/v1/**", forward)
    return page, open_page, writes


def private(page):
    assert not UNSEEN.search(page.locator("body").inner_text())
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# ── 먼저 정할 글(긴급인지) ──

def test_uncertain_inquiry_reloads_when_judging_is_blocked(screen):
    data = card(draft={"text": "[TEST] 초안", "risk_reason": "[TEST] 다친 일인지 분명하지 않아요."})
    data["request"]["risk_level"] = "uncertain"
    page = screen(data)
    page.get_by_text("일반인지 긴급인지 정해 주세요", exact=True).wait_for()
    assert page.get_by_text("다친 일인지 분명하지 않아요", exact=False).is_visible()
    assert not page.get_by_label("답장 내용").count()
    sent = []

    def judge(route):
        sent.append(route.request.post_data_json)
        if len(sent) == 1:
            data["card"]["version"] = 2
            return route.fulfill(status=409, json={"error": {"code": "CARD_VERSION_CONFLICT", "message": "바뀌었어요."}})
        return route.fulfill(json={"request": {}})

    page.route("**/cards/*/reclassify", judge)
    page.get_by_role("button", name="일반으로").click()
    page.get_by_text("그 사이 글이 바뀌어서 새로 불러왔어요", exact=False).wait_for()
    page.wait_for_timeout(300)
    page.get_by_role("button", name="일반으로").click()
    page.wait_for_function("() => !document.body.innerText.includes('그 사이 글이 바뀌어서')")
    assert [s["version"] for s in sent] == [1, 2] and sent[1] == {"version": 2, "risk_level": "normal", "reason": "담임 판단"}


def test_uncertain_consultation_is_not_offered_a_reclassify_button(screen):
    """서버는 문의·민원만 다시 분류한다. 상담에 일반/긴급을 내면 늘 409"""
    data = card(kind="consult_slots")
    data["request"].update(type="consultation", risk_level="uncertain")
    page = screen(data)
    page.locator(".bbar").wait_for()
    page.wait_for_timeout(300)
    assert not page.get_by_role("button", name="일반으로").count() and not page.get_by_role("button", name="긴급으로").count()
    private(page)


def test_first_to_decide_offers_buttons_only_where_the_server_reclassifies(screen):
    def row(kind, title):
        return dict(id=str(uuid4()), kind="consult_slots" if kind == "consultation" else "reply_draft", version=1, status="pending",
                    status_label="확인 필요", child_name="하늘", request_type=kind, title=title, is_urgent=False)
    judges = [row("inquiry", "[TEST] 문의 글"), row("consultation", "[TEST] 상담 글")]

    def cards(route):
        f = re.search(r"filter=(\w+)", route.request.url)
        items = judges if f and f.group(1) == "uncertain" else []
        return route.fulfill(json=dict(items=items, total=len(items), counts={}))

    page = screen(card(), "/teacher/checks")
    page.route(re.compile(r"/api/v1/cards\?"), cards)
    page.route(re.compile(r"/api/v1/cards/[0-9a-f-]{36}$"), lambda r: r.fulfill(json=card()))
    page.goto("http://localhost/teacher/inbox")
    page.get_by_text("먼저 정할 글 2", exact=True).wait_for()
    asked, consult = page.locator("article.judge").nth(0), page.locator("article.judge").nth(1)
    assert asked.get_by_role("button", name="일반으로").is_visible()
    assert not consult.get_by_role("button").count()
    consult.get_by_role("link").click()
    page.wait_for_url(f"**/teacher/inbox/{judges[1]['id']}")


# ── 보류·다시 보기 ──

def test_hold_days_skip_a_long_break_and_wait_for_closed_days(live, client, parent, teacher):
    # 12/24~2/20 휴원(59일) 중에 보류하면 방학이 끝난 2/22부터 골라요. 쉬는 날을 못 읽었으면 날짜를 추정하지 않고 다시 시도를 보여요.
    page, open_page, _ = live
    _, cid = create(client, parent, type="inquiry", body="[TEST] 준비물이 뭐예요?")
    data = client.get(f"/api/v1/cards/{cid}", headers=teacher).json()
    data["card"]["status"], data["request"]["status"] = "in_review", "awaiting_review"
    page.route(re.compile(rf"/api/v1/cards/{cid}$"), lambda r: r.fulfill(json=data))
    broken = [True]

    def closed(route):
        if broken[0]:
            return route.fulfill(status=503, json={"error": {"code": "UNAVAILABLE", "message": "[TEST]"}})
        query = parse_qs(urlsplit(route.request.url).query)
        day, last, days = date.fromisoformat(query["from"][0]), date.fromisoformat(query["to"][0]), []
        while day <= last:
            if day.weekday() > 4 or date(2026, 12, 24) <= day <= date(2027, 2, 20):
                days.append(str(day))
            day += timedelta(days=1)
        return route.fulfill(json={"items": [], "closed_days": days})

    page.route(re.compile(r"/api/v1/calendar\?"), closed)
    page.clock.set_fixed_time("2026-12-24T03:00:00Z")
    open_page("teacher", f"/teacher/inbox/{cid}")
    page.get_by_role("button", name="더 보기").click()
    page.get_by_role("menuitem", name=re.compile("^보류")).click()
    page.get_by_role("radio", name="자료를 찾고 있어요").click()
    page.get_by_text("원 쉬는 날을 불러오지 못했어요.").wait_for()
    days = page.get_by_role("radiogroup", name="다시 볼 날").get_by_role("radio")
    assert not days.count() and page.get_by_role("button", name="보류하기").is_disabled()
    broken[0] = False
    page.get_by_role("button", name="다시 시도").click()
    days.first.wait_for()
    assert days.all_inner_texts() == ["다음 등원일\n2/22", "그다음 등원일\n2/23"]
    private(page)


def test_add_event_shows_why_the_server_refused(live, client, director):
    page, open_page, _ = live
    page.route(re.compile(r"/api/v1/calendar/events$"), lambda r: r.fulfill(status=422, json={
        "error": {"code": "VALIDATION_FAILED", "message": "쉬는 날은 원 전체 자료로만 정할 수 있어요."}}))
    open_page("teacher", "/teacher/calendar")
    page.get_by_label("일정이 나온 자료").select_option(index=1)
    page.get_by_label("일정 이름").fill("[TEST] 재량 휴업")
    page.get_by_role("button", name="확인하고 더하기").click()
    page.get_by_role("alert").filter(has_text="쉬는 날은 원 전체 자료로만 정할 수 있어요.").wait_for()


def test_hold_then_resume_on_the_server(live, client, parent, teacher):
    page, open_page, writes = live
    rid, cid = create(client, parent, type="inquiry", body="[TEST] 내일 준비물이 뭐예요?")
    before = client.get(f"/api/v1/cards/{cid}", headers=teacher).json()
    if before["card"]["status"] not in ("pending", "in_review") or before["request"]["status"] != "awaiting_review":
        pytest.skip(f"모의 서버가 만든 글 상태가 확인 필요가 아님: {before['card']['status']}/{before['request']['status']}")
    open_page("teacher", f"/teacher/inbox/{cid}")
    page.get_by_role("button", name="더 보기").click()
    page.get_by_role("menuitem", name=re.compile("^보류")).click()
    page.get_by_role("radio", name="자료를 찾고 있어요").click()
    page.get_by_role("radiogroup", name="다시 볼 날").get_by_role("radio").first.click()  # 주말·휴원이면 '내일'이 없어요
    page.get_by_role("button", name="보류하기").click()
    page.get_by_text(re.compile("^보류했어요 · ")).wait_for()
    page.wait_for_url("**/teacher/inbox")
    held = client.get(f"/api/v1/cards/{cid}", headers=teacher).json()
    assert held["card"]["status"] == "on_hold" and held["request"]["status"] == "on_hold"
    listed = client.get("/api/v1/cards?filter=on_hold&size=50", headers=teacher).json()["items"]
    page.get_by_role("tab", name=re.compile("대기 중")).click()
    page.get_by_text(f"보류한 글 {len(listed)}", exact=True).wait_for()
    page.locator(f'a[href="/teacher/inbox/{cid}"]').first.click()
    page.get_by_text("보류한 글이에요", exact=True).wait_for()
    page.get_by_text(re.compile("에 다시 볼게요")).first.wait_for()
    private(page)
    page.get_by_role("button", name="지금 다시 보기").click()
    page.get_by_role("textbox", name="답장 내용").wait_for()
    after = client.get(f"/api/v1/cards/{cid}", headers=teacher).json()
    assert after["card"]["status"] == "pending"
    assert [w[1].rsplit("/", 1)[1] for w in writes if w[1].startswith("/api/v1/cards/")] == ["decisions", "decisions"]


def test_hold_set_by_a_review_is_waited_out(screen):
    """다시 보기(resume)는 요청도 보류일 때만 된다. 검토가 걸어 둔 보류(카드만 on_hold)에 버튼을 내면 409"""
    page = screen(card(status="on_hold", draft={"text": "[TEST] 초안"}))
    page.get_by_text("보류해 둔 글이에요", exact=True).wait_for()
    assert not page.get_by_role("button", name="지금 다시 보기").count() and not page.get_by_label("답장 내용").count()
    assert not page.get_by_role("button", name="더 보기").count()


def test_unassigned_letter_has_no_menu(screen):
    page = screen(card(status="unassigned", draft={"text": "[TEST] 초안"}))
    page.get_by_text("담당 선생님을 정하고 있는 글이에요", exact=True).wait_for()
    assert not page.get_by_role("button", name="더 보기").count() and not page.get_by_label("답장 내용").count()


# ── 보낸 뒤 마무리 ──

@pytest.mark.parametrize("kind", ["inquiry", "complaint"])
def test_only_a_sent_complaint_is_closed_by_hand(screen, kind):
    """처리 완료(complete)는 보낸 민원 답장에만 된다(서버 규칙)"""
    data = card(status="done", draft={"text": "[TEST] 보낸 답"})
    data["request"].update(type=kind, status="sent_or_booked", parent_confirmed_at=AT.format(5))
    page = screen(data)
    page.locator(".bbar").wait_for()
    page.wait_for_timeout(300)
    done = page.get_by_role("button", name="처리 완료")
    if kind == "inquiry":
        assert not done.count()
        page.get_by_text("처리가 끝난 글이에요", exact=True).first.wait_for()
        return
    sent = []
    page.route("**/cards/*/decisions", lambda r: (sent.append(r.request.post_data_json), r.fulfill(json={}))[1])
    done.click()
    page.get_by_text("처리 완료했어요", exact=True).wait_for()
    assert sent == [{"version": 1, "decision": "complete"}]


# ── 정정 후보 ──

def test_revision_sent_but_not_marked_says_it_was_sent(web, monkeypatch):
    monkeypatch.setattr(backend, "users", store)
    page, open_page, *_ = web
    rid, note = "r-" + str(uuid4()), str(uuid4())
    review = dict(id=rid, version=3, kind="daily_note", reason="H8", reason_note=None, child_name="하늘", request_preview=None,
                  event_check=None, allowed_actions=["confirm"], preparation=None, missing_fields=[],
                  target=dict(work_type="daily_note", source_kind="daily_note_revision", source_id=note, card_id=None,
                              daily_note_id=note, consultation_note_id=None))
    calls = []

    def hit(route):
        path = urlsplit(route.request.url).path
        calls.append((route.request.method, path))
        if path.endswith(f"/revisions/{rid}"):
            return route.fulfill(json=dict(version=4, daily_note_id=note, content=dict(items=[
                dict(key="day", label="오늘 활동", value="[TEST] 공 굴리기도 했어요.", source=dict(type="teacher_input"))])))
        if path.endswith("/correct"):
            return route.fulfill(json={})
        if path.endswith("/decisions"):
            return route.fulfill(status=500, json={"error": {"code": "INTERNAL", "message": "잠시 뒤 다시"}})
        return route.fulfill(json=dict(items=[review], total=1, page=1, size=100))

    page.route(re.compile(r"/api/v1/(daily-notes/|staff/reviews)"), hit)
    open_page("teacher", f"/teacher/notes/revisions/{rid}")
    page.get_by_label("정정 후보 안내").wait_for()
    page.get_by_text("보낸 알림장 뒤에 더한 활동을 붙였어요. 정정해서 보내기를 눌러야 보호자에게 가요.", exact=True).wait_for()
    page.get_by_role("button", name="정정해서 보내기").click()
    page.get_by_text("정정한 알림장은 보냈어요. 확인 표시만 남기지 못했어요", exact=False).wait_for()
    page.get_by_role("button", name="확인 남기기").click()
    page.wait_for_timeout(500)
    assert [c for c in calls if c[1].endswith("/correct")] == [("POST", f"/api/v1/daily-notes/{note}/correct")]


# ── 보낸 알림장 앱 알림 띠 ──

def test_delivery_result_that_fails_to_load_is_not_hidden(web, monkeypatch):
    monkeypatch.setattr(backend, "users", store)
    page, open_page, *_ = web
    inp = str(uuid4())
    note = dict(id=str(uuid4()), child_id=str(seed.CHILD), child_name="하늘", input_id=inp, status="sent", version=1,
                sent_at=AT.format(1), confirmed_at=AT.format(1), open_checks=[], note_date="2026-12-18", content=dict(items=[]), photos=[], replies=[])
    page.route(re.compile(r"/api/v1/daily-notes\?"), lambda r: r.fulfill(json=dict(items=[note], total=1)))
    page.route(re.compile(rf"/delivery$"), lambda r: r.fulfill(status=500, json={"error": {"code": "INTERNAL", "message": "x"}}))
    open_page("teacher", "/teacher/notes/history?date=2026-12-18")
    page.get_by_text("앱 알림 발송 결과를 불러오지 못했어요.", exact=True).wait_for()
    assert page.get_by_role("button", name="다시 불러오기").is_visible()


# ── 통학버스(모의 운행) ──

def test_bus_run_starts_and_ends_on_the_server(live, client, teacher):
    page, open_page, writes = live
    page.context.grant_permissions(["geolocation"])
    page.context.set_geolocation({"latitude": 37.49, "longitude": 127.06})
    open_page("teacher", "/teacher/bus")
    page.get_by_role("button", name=re.compile("운행 시작$")).click()
    page.get_by_text("운행 중", exact=False).first.wait_for()
    run = next(r for r in store.state().bus_runs.values() if r["status"] == "running")
    assert run["teacher_id"] == seed.TEACHER
    page.get_by_role("button", name="운행 끝내기").click()
    page.get_by_role("dialog", name="운행 끝내기").get_by_role("button", name="운행 끝내기").click()
    page.get_by_text("운행을 마쳤어요", exact=True).wait_for()
    assert store.state().bus_runs[run["id"]]["status"] == "ended"
    private(page)
    # 휴대폰 뒤로 가기는 끝내기 시트만 닫는다(화면을 나가지 않음)
    page.get_by_role("button", name=re.compile("운행 시작$")).click()
    page.get_by_role("button", name="운행 끝내기").click()
    page.get_by_role("dialog", name="운행 끝내기").wait_for()
    page.wait_for_timeout(300)  # 시트가 방문 기록을 한 칸 쌓을 때까지
    page.go_back()
    page.get_by_role("dialog", name="운행 끝내기").wait_for(state="detached")
    assert urlsplit(page.url).path == "/teacher/bus"


# ── 지난 날 사진 가정에 보내기 ──

def test_past_day_photos_go_home_with_that_day(live, client, teacher):
    """지난 날을 고르면 그날 사진을 그날 날짜(taken_on)로 보낸다. 확인할 얼굴이 남은 사진은 빼고 이유를 알린다"""
    page, open_page, writes = live
    past, ok, held = "2026-12-21", str(uuid4()), str(uuid4())
    face = lambda pid: dict(id=str(uuid4()), box=[0, 0, 1, 1], decision="auto", child_id=str(seed.CHILD), candidates=[])
    day = dict(items=[dict(id=pid, status="ready", file_url=f"/api/v1/files/{pid}", faces=[face(pid)]) for pid in (ok, held)],
               children=[dict(child_id=str(seed.CHILD), photo_ids=[ok, held])], blurry=[], review=[], unclassified=[])
    sent = []

    def photos(route):
        url = route.request.url
        if "/publish" in url:
            sent.append((urlsplit(url).query, route.request.post_data_json))
            if len(sent) == 1:
                return route.fulfill(status=409, json={"error": {"code": "INVALID_TRANSITION", "message": "확인할 얼굴이 있어요.",
                                                                  "details": {"faces": [{"photo_id": held}]}}})
            return route.fulfill(json={"photo_ids": route.request.post_data_json["photo_ids"]})
        return route.fulfill(json=day if f"taken_on={past}" in url else dict(day, items=[], children=[]))

    page.route(re.compile(r"/api/v1/classrooms/[^/]+/class-photos(\?|/publish)"), photos)
    page.route(re.compile(r"/api/v1/files/"), lambda r: r.fulfill(status=404))
    open_page("teacher", f"/teacher/photos?date={past}")
    page.get_by_role("group", name="보낼 곳").get_by_role("button", name=re.compile("가정에 보내기")).click()
    page.get_by_role("dialog", name="가정에 보내기").get_by_role("button", name=re.compile("^다음 · 2장")).click()
    page.get_by_role("button", name=re.compile(r"2장 · 1가정에 보내기")).click()
    page.get_by_text("확인할 얼굴 1개가 있는 사진 1장은 제외했어요", exact=False).wait_for()
    page.get_by_role("button", name=re.compile(r"1장 · 1가정에 보내기")).click()
    page.get_by_text("1장을 1가정 앨범에 보냈어요.", exact=True).wait_for()
    assert [q for q, _ in sent] == [f"taken_on={past}"] * 2
    assert sent[0][1] == {"photo_ids": [ok, held]} and sent[1][1] == {"photo_ids": [ok]}
    private(page)



@pytest.mark.parametrize("names", [("a.png", "broken.jpg", "b.png"), ("image.jpg",) * 3], ids=["names", "same-name"])
def test_broken_photo_is_left_out_and_the_rest_are_uploaded(live, names):
    """묶음에 깨진 사진이 하나 섞이면 서버가 그 파일 이름을 알려 준다. 그 사진만 빼고 다시 보내고 이름을 보여 준다.
    폰에서 바로 찍은 사진처럼 이름이 모두 같아도 멀쩡한 사진은 빠지지 않는다"""
    page, open_page, _ = live
    posts = []

    def photos(route):
        if route.request.method != "POST":
            return route.fulfill(json=dict(items=[], children=[], blurry=[], review=[], unclassified=[]))
        body = route.request.post_data_buffer
        parts = re.findall(rb'name="files"; filename="([^"]*)"\r\n(?:[^\r]+\r\n)*\r\n(\[TEST\])?', body)
        posts.append(len(parts))
        broken = next((name.decode() for name, bad in parts if bad), None)
        if broken:
            return route.fulfill(status=422, json={"error": {"code": "VALIDATION_FAILED", "message": "사진을 읽지 못했어요.",
                                                              "details": {"filename": broken, "problem": "사진을 읽지 못했어요."}}})
        return route.fulfill(status=201, json={"items": []})

    page.route(re.compile(r"/api/v1/classrooms/[^/]+/class-photos(\?.*)?$"), photos)
    open_page("teacher", "/teacher/photos")
    page.get_by_role("button", name="사진 올리기").click()
    png = seed.feed_png()
    page.get_by_label("사진 고르기").set_input_files([
        dict(name=names[0], mimeType="image/png", buffer=png), dict(name=names[1], mimeType="image/jpeg", buffer=b"[TEST]"),
        dict(name=names[2], mimeType="image/png", buffer=png)])
    page.get_by_role("button", name="3장 올리기").click()
    page.get_by_text(f"2장은 올렸어요. 이 사진은 올리지 못했어요: {names[1]} (사진을 읽지 못했어요.)", exact=True).wait_for()
    assert posts == [3, 2]
    private(page)

# ── 오늘 케어 시각 ──

def test_care_time_is_shown_as_written_or_asked_to_check(live):
    """보호자가 쓴 시각은 그대로, 서버가 시각을 못 뽑았으면 '시간 확인'(추측하지 않음). 홈과 케어 화면이 같은 말"""
    page, open_page, _ = live
    now = datetime.now(timezone.utc).isoformat()
    base = dict(status="received", status_label="접수", updated_at=now, created_at=now, next_action="confirm", version=1,
                unregistered_pickup=False, child_id=str(seed.CHILD), child_name="하늘", completed_at=None)
    items = [dict(base, id=str(uuid4()), type="medication", title="[TEST] 감기약", medication_time=None, missing_fields=["medication_time"]),
             dict(base, id=str(uuid4()), type="medication", title="[TEST] 해열제", medication_time="점심 식후", missing_fields=[])]
    page.route(re.compile(r"/api/v1/care-requests\?"), lambda r: r.fulfill(json=dict(items=items, total=2)))
    open_page("teacher", "/teacher/care")
    page.get_by_text("시간 확인", exact=True).first.wait_for()
    assert page.get_by_text("점심 식후", exact=True).first.is_visible()
    private(page)
    page.goto("http://localhost/teacher/home")
    page.get_by_text("시간 확인", exact=False).first.wait_for()


# ── 맡은 반이 없는 선생님 ──

def test_teacher_without_a_class_sees_one_message_not_errors(live, client):
    """보조 선생님(teacher03)은 없는 반 번호로 불러 화면마다 오류가 나던 대신 '맡은 반이 없어요' 하나를 본다"""
    import json
    page, _, _ = live
    asked = []
    page.on("request", lambda r: asked.append(urlsplit(r.url).path) if "/classrooms/" in r.url else None)
    data = client.post("/api/v1/auth/login", json={"login_id": "teacher03", "password": seed.DEMO_PASSWORD}).json()
    assert data["user"]["classroom_ids"] == []
    page.add_init_script(f"sessionStorage.setItem('yuchion.user', JSON.stringify({json.dumps(data['user'])}));"
                         f"sessionStorage.setItem('yuchion.token', {json.dumps(data['access_token'])});")
    for path in ("/teacher/home", "/teacher/care", "/teacher/photos", "/teacher/class-consents"):
        page.goto("http://localhost" + path)
        page.get_by_text("맡은 반이 없어요", exact=True).first.wait_for()
        assert "불러오지 못했어요" not in page.locator("body").inner_text()
    assert asked == []
    private(page)
