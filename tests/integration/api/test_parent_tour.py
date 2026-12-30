"""[TEST] 보호자 화면을 빌드한 웹으로 하나씩 열어 본다: 못 불러옴·콘솔 오류·가로 넘침·깨진 글자가 없어야 해요. 폭 390·1280."""

import json
import re
from urllib.parse import urlsplit

import pytest

from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_mt_web_reviews import DIST, browser as browser

PATHS = ["/parent/home", "/parent/all", "/parent/all/care-history", "/parent/all/me", "/parent/schedule", "/parent/buddy",
         "/parent/notifications", "/parent/memory", "/parent/feed", "/parent/feed?tab=org", "/parent/feed?tab=meetup",
         "/parent/feed?tab=neighborhood", "/parent/child", "/parent/requests", "/parent/consultations", "/parent/bus",
         "/consents", "/account", "/parent/old/home", "/parent/old/requests",
         "/parent/old/requests/new", "/parent/old/feed", "/parent/old/consultations"]
BAD = re.compile(r"\[object|undefined|NaN|\bnull\b|Traceback|Internal Server")


@pytest.fixture(params=[390, 1280])
def tour(request, browser, client):
    from app.core.config import settings
    if settings.data_backend == "db":
        request.getfixturevalue("seeded_db")
    page = browser.new_page(viewport={"width": request.param, "height": 844}, reduced_motion="reduce")
    page.set_default_timeout(15000)
    seen = {"console": [], "http": []}
    page.on("console", lambda m: seen["console"].append(m.text[:200]) if m.type == "error" else None)
    page.on("pageerror", lambda e: seen["console"].append(str(e)[:200]))

    def route(r):
        req, url = r.request, urlsplit(r.request.url)
        if url.netloc != "localhost":
            return r.abort()
        if req.resource_type == "document":
            return r.fulfill(path=DIST / "index.html")
        if not url.path.startswith("/api/"):
            asset = (DIST / url.path.lstrip("/")).resolve()
            return r.fulfill(path=asset) if asset.is_relative_to(DIST) and asset.is_file() else r.abort()
        if url.path.endswith("/stream"):
            return r.fulfill(status=204)
        res = client.request(req.method, f"{url.path}?{url.query}", content=req.post_data,
                             headers={"Authorization": req.headers.get("authorization", ""), "Content-Type": "application/json"})
        if res.status_code >= 400:
            seen["http"].append(f"{req.method} {url.path}?{url.query} {res.status_code} {res.text[:120]}")
        return r.fulfill(status=res.status_code, body=res.content, content_type=res.headers.get("content-type"))

    page.route("**/*", route)
    if "anon" in request.node.name:  # 로그인 안 한 채로 시작하는 시험(가입)
        yield page, seen
        page.close()
        return
    session = client.post(f"{BASE}/auth/login", json={"login_id": "director01" if "director" in request.node.name else "parent01", "password": seed.DEMO_PASSWORD}).json()
    page.add_init_script(f"sessionStorage.setItem('yuchion.user', JSON.stringify({json.dumps(session['user'])}));"
                         f"sessionStorage.setItem('yuchion.token', {json.dumps(session['access_token'])});")
    yield page, seen
    page.close()


def test_every_parent_screen_opens_clean(tour):
    opens_clean(tour, PATHS)


DIRECTOR_PATHS = ["/director/overview", "/director/reviews", "/director/care", "/director/notifications", "/director/memory",
                  "/director/feed", "/director/feed?tab=album", "/director/class-consents", "/director/join-requests",
                  "/director/invites", "/director/setup", "/director/inbox", "/consents", "/account"]


def test_every_director_screen_opens_clean(tour):
    opens_clean(tour, DIRECTOR_PATHS)


def opens_clean(tour, paths):
    page, seen = tour
    problems = []
    for path in paths:
        seen["console"].clear(), seen["http"].clear()
        page.goto("http://localhost" + path)
        page.locator("#root > *").first.wait_for()
        page.wait_for_timeout(1200)
        body = page.locator("body").inner_text()
        over = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        if over > 0:
            problems.append(f"{path} 가로 넘침 {over}px")
        if m := BAD.search(body):
            problems.append(f"{path} 깨진 글자 {m.group(0)!r}")
        for line in seen["console"]:
            problems.append(f"{path} 콘솔 {line}")
        for line in seen["http"]:
            problems.append(f"{path} 서버 {line}")
        if "불러오지 못했" in body or "없는 화면" in body:
            problems.append(f"{path} 화면이 못 불러옴: {body[:120]!r}")
    print("\n".join(problems))
    assert not problems


def test_consents_back_and_quit_lead_to_the_new_parent_screens(tour):
    """동의 내역의 뒤로가기는 홈이 아니라 내 정보, 탈퇴는 '준비 중'이 아니라 계정 관리로 이어진다."""
    page, _ = tour
    page.goto("http://localhost/consents")
    page.get_by_role("button", name="탈퇴하기").wait_for()
    page.get_by_role("link", name="내 정보").first.click()
    page.wait_for_url("**/parent/all/me")
    page.go_back()
    page.get_by_role("button", name="탈퇴하기").click()
    page.wait_for_url("**/account")
    assert "준비 중" not in page.locator("body").inner_text()
    page.get_by_text("시연 계정은 휴대폰 번호 계정이 아니라서").wait_for()


def test_search_in_all_finds_the_screens_in_the_bottom_menu(tour):
    """12/30 QA: 요청 화면이 "묻고 전하기에서 말하면"이라고 안내하는데 전체에서 그 이름을 찾으면 없다고 나왔다."""
    page, _ = tour
    page.goto("http://localhost/parent/all")
    search, found = page.get_by_label("기능 찾기"), page.locator("main .li p.t")
    search.wait_for()
    assert "묻고 전하기" not in found.all_inner_texts()  # 평소에는 메뉴와 겹치지 않게 넣지 않는다
    search.fill("묻고 전하기")
    found.filter(has_text="묻고 전하기").wait_for()
    assert found.all_inner_texts() == ["묻고 전하기"]
    page.locator("main .li").first.click()
    page.wait_for_url("**/parent/buddy")


def test_notification_without_request_still_leads_somewhere(tour):
    """댓글 알림을 누르면 늘 동네 칸으로 가던 것: 그 글 하나가 댓글까지 펼쳐져 열린다."""
    page, _ = tour
    page.goto("http://localhost/parent/notifications")
    row = page.get_by_role("button", name="새 댓글이 달렸어요")
    if not row.count():
        pytest.skip("이 자료에는 댓글 알림이 없어요")
    row.first.click()
    page.wait_for_url("**/parent/feed?post=*")


def test_corrected_note_alert_opens_that_note_and_that_child(tour, client):
    """지난 알림장을 고친 알림은 받은 날과 알림장 날짜가 다르고, 고른 아이가 아닌 둘째의 것일 수 있다. 그 알림장이 열려야 한다."""
    page, seen = tour
    login = client.post(f"{BASE}/auth/login", json={"login_id": "parent01", "password": seed.DEMO_PASSWORD}).json()
    me = client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {login['access_token']}"}).json()
    second = dict(me["children"][0], id="6a2e8de4-0869-4bff-85e2-bd61d036d18c", display_name="둘째")
    note_id = "11111111-2222-4333-8444-555555555555"
    note = dict(id=note_id, child_id=second["id"], classroom_id=second["classroom_id"], note_date="2026-12-21", status="sent", version=2,
                content={"items": [{"key": "day", "label": "반 활동", "value": "[TEST] 고친 활동", "sources": []}]}, photos=[], replies=[], open_checks=[],
                sent_at="2026-12-21T16:00:00+09:00", corrected_at="2026-12-24T09:00:00+09:00")
    page.route("**/api/v1/me", lambda r: r.fulfill(json=dict(me, children=[*me["children"], second])))
    page.route("**/api/v1/daily-notes?*", lambda r: r.fulfill(json={"items": [note] if "date=2026-12-21" in r.request.url else [], "total": 0}))
    page.route("**/api/v1/notifications?*", lambda r: r.fulfill(json={"total": 1, "items": [{
        "id": 1, "kind": "note_corrected", "title": "알림장이 고쳐졌어요", "body": None, "request_id": None, "subject_type": "daily_note",
        "subject_id": note_id, "target": {"kind": "daily_note", "id": note_id, "child_id": second["id"], "note_date": note["note_date"]}, "read_at": "2026-12-24T09:10:00+09:00", "deliver_after": "2026-12-24T09:00:00+09:00"}]}))
    page.goto("http://localhost/parent/notifications")
    page.get_by_role("button", name="알림장이 고쳐졌어요").first.click()
    page.wait_for_url("**/parent/notes/2026-12-21")
    page.get_by_text("[TEST] 고친 활동").wait_for()


@pytest.mark.parametrize("kids", [1, 2])
def test_alerts_say_which_child_when_there_are_two(tour, client, kids):
    """아이가 둘이면 알림 줄 앞에 아이 이름을 붙인다. 하나면 붙이지 않는다. 같은 글이라도 아이가 다르면 합치지 않는다."""
    page, _ = tour
    login = client.post(f"{BASE}/auth/login", json={"login_id": "parent01", "password": seed.DEMO_PASSWORD}).json()
    me = client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {login['access_token']}"}).json()
    second = dict(me["children"][0], id="6a2e8de4-0869-4bff-85e2-bd61d036d18c", display_name="둘째")
    page.route("**/api/v1/me", lambda r: r.fulfill(json=dict(me, children=[*me["children"], second][:kids])))
    row = dict(kind="consultation_booked", title="상담 예약 확정", body="12월 26일 (토) 15:00~15:30 · 대면 상담",
               request_id="11111111-2222-4333-8444-555555555556",
               subject_type=None, subject_id=None, read_at=None, deliver_after="2026-12-24T09:00:00+09:00")
    page.route("**/api/v1/notifications?*", lambda r: r.fulfill(json={"total": 2, "items": [
        dict(row, id=1, child_name=me["children"][0]["display_name"]), dict(row, id=2, child_name="둘째")]}))
    page.goto("http://localhost/parent/notifications")
    rows = page.get_by_role("button", name=re.compile("상담 예약 확정.*12월 26일 \\(토\\) 15:00~15:30"))
    rows.first.wait_for()
    names = [rows.nth(i).inner_text() for i in range(rows.count())]
    if kids == 2:
        assert [n.split("\n")[0] for n in names] == [f"{me['children'][0]['display_name']} · 상담 예약 확정", "둘째 · 상담 예약 확정"]
    else:
        assert [n.split("\n")[0] for n in names] == ["상담 예약 확정", "상담 예약 확정"]


def test_each_new_answer_is_its_own_alert_line(tour):
    """같은 글에 답이 세 번 오면 알림도 세 줄이다(전에는 한 줄로 합쳐졌어요). 줄마다 어느 글인지 첫 줄이 보인다."""
    page, _ = tour
    rid = "11111111-2222-4333-8444-555555555557"
    row = dict(kind="sent_or_booked", title="답변 도착", body="선생님이 답했어요", request_id=rid, subject_type=None, subject_id=None,
               read_at=None, child_name=None, request_type="inquiry", request_title="[TEST] 내일 준비물이 뭐예요")
    page.route("**/api/v1/notifications?*", lambda r: r.fulfill(json={"total": 3, "items": [
        dict(row, id=i, deliver_after=f"2026-12-24T1{i}:00:00+09:00") for i in (3, 2, 1)]}))
    page.goto("http://localhost/parent/notifications")
    rows = page.get_by_role("button", name=re.compile("답변 도착"))
    rows.first.wait_for()
    texts = [rows.nth(i).inner_text() for i in range(rows.count())]
    assert len(texts) == 3, texts
    assert all("“[TEST] 내일 준비물이 뭐예요”" in t for t in texts), texts


def test_home_header_shows_the_class_name(tour, client):
    """홈 머리에 아이의 반 이름이 나온다(로그인·내 정보 응답의 children[].classroom_name)."""
    page, _ = tour
    page.goto("http://localhost/parent/home")
    token = page.evaluate("sessionStorage.getItem('yuchion.token')")
    me = client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {token}"}).json()
    name = me["children"][0]["classroom_name"]
    assert name
    page.get_by_role("heading", name=re.compile("의 오늘")).wait_for()
    assert name in page.locator("header.hero").inner_text()


def test_director_reaches_setup_invites_and_consents_from_my_info(tour):
    """원장의 원 준비·초대·연결 요청·동의 내역은 '내 정보' 시트에 있다. 웹 폭에서도 그 버튼이 보여야 한다."""
    page, _ = tour
    page.goto("http://localhost/director/overview")
    page.get_by_role("button", name="내 정보").click()
    for name, url in (("원 준비", "**/director/setup"), ("초대 보내기", "**/director/invites"), ("보호자 연결 요청", "**/director/join-requests")):
        page.get_by_role("button", name=name).click()
        page.wait_for_url(url)
        page.get_by_role("button", name="내 정보").click()


def test_director_overdue_tile_lists_only_overdue_requests(tour, client):
    """원장 현황의 '처리 기한 지남'은 '대기 중'과 같은 목록이 아니라, 기한이 지난 요청만 보여 준다."""
    page, _ = tour
    page.goto("http://localhost/director/overview")
    token = page.evaluate("sessionStorage.getItem('yuchion.token')")
    head = {"Authorization": f"Bearer {token}"}
    late = client.get(f"{BASE}/overview", headers=head).json()["delayed"]
    waiting = client.get(f"{BASE}/overview", headers=head).json()["waiting"]
    page.get_by_role("link", name=re.compile("처리 기한 지남")).click()
    page.wait_for_url("**/director/inbox?queue=delayed")
    page.get_by_text("처리 기한이 지난 요청만 보고 있어요").wait_for()
    page.wait_for_timeout(1500)
    rows = page.locator('a[href*="/director/inbox/"]').count()
    selected=client.get(f"{BASE}/cards?queue=delayed&size=100",headers=head).json()
    assert selected["total"]==late and all(r["is_delayed"] for r in selected["items"])
    assert rows == late, (rows, late, waiting)
    page.get_by_role("button", name="모두 보기").click()
    page.wait_for_url("**/director/inbox?queue=waiting")
    page.wait_for_timeout(1000)
    assert page.locator('a[href*="/director/inbox/"]').count() == waiting


def test_unsent_post_survives_the_app_being_closed(tour):
    """폰이 뒤에 있는 앱을 꺼도(다시 열기 = 새로 불러오기) 쓰던 글이 남고, '지우고 닫기'를 하면 지워진다."""
    page, _ = tour
    page.goto("http://localhost/parent/feed")
    write = page.get_by_role("button", name=re.compile("에 글쓰기$"))
    write.click()
    page.get_by_role("button", name="사진 없이 글만 쓰기").click()
    page.get_by_label("내용").fill("[TEST] 쓰다 만 글")
    page.reload()
    write.click()
    assert page.get_by_label("내용").input_value() == "[TEST] 쓰다 만 글"
    page.get_by_role("button", name="닫기", exact=True).click(position={"x": 5, "y": 5})  # 창 바깥을 누른다
    page.get_by_role("button", name="지우고 닫기").click()
    page.get_by_label("내용").wait_for(state="detached")
    write.click()
    page.get_by_role("button", name="사진 없이 글만 쓰기").click()
    assert page.get_by_label("내용").input_value() == ""
