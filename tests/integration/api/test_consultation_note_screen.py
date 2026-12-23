"""[TEST] 빌드한 웹에서 녹음을 올리고 상담 기록을 고쳐 확정하는 데까지 눌러 봐요. AI 자리에는 시험용 대본을 써요."""

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.api.test_consultations import audio_context as audio_context
from tests.integration.api.test_consultations import consultation_backend as consultation_backend
from tests.integration.api.test_mt_web_reviews import DIST, browser as browser, web as web


@pytest.fixture(params=[390, 1280])
def note_page(request, browser, client, audio_context):
    ctx = audio_context
    ctx.bid, ctx.rid = booking(ctx, datetime.now(timezone.utc) - timedelta(hours=2))
    ctx.url = f"{BASE}/consultations/{ctx.bid}"
    page = browser.new_page(viewport={"width": request.param, "height": 844}, reduced_motion="reduce")
    page.set_default_timeout(15000)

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
        body = dict(content=req.post_data, headers={"Content-Type": "application/json"})
        if url.path.endswith("/recordings"):  # 브라우저 도구가 올린 파일의 내용은 넘겨주지 않아 같은 파일을 여기서 싣는다
            body = dict(files={"file": (ctx.audio.name, ctx.audio.read_bytes())}, headers={})
        body["headers"]["Authorization"] = req.headers.get("authorization", "")
        res = client.request(req.method, f"{url.path}?{url.query}", **body)
        return r.fulfill(status=res.status_code, body=res.content, content_type=res.headers.get("content-type"))

    page.route("**/*", route)
    session = client.post(f"{BASE}/auth/login", json={"login_id": "teacher01", "password": seed.DEMO_PASSWORD}).json()
    page.add_init_script(f"sessionStorage.setItem('yuchion.user', JSON.stringify({json.dumps(session['user'])}));"
                         f"sessionStorage.setItem('yuchion.token', {json.dumps(session['access_token'])});")

    def show():
        page.goto(f"http://localhost/teacher/consults/{ctx.rid}")

    def saved():
        return client.get(ctx.url + "/note", headers={"Authorization": f"Bearer {session['access_token']}"}).json()

    show()
    page.locator("input[type=file]").set_input_files(ctx.audio)
    page.get_by_text("기록 초안을 확인하고 확정해 주세요").wait_for(timeout=20000)  # 화면이 5초마다 진행을 묻는다
    yield page, show, saved
    page.close()


def row(page, number):
    group = page.get_by_role("group", name=f"함께 정한 일 {number}", exact=True)
    return [group.get_by_label(name, exact=True) for name in ("무엇을", "누가", "언제")]


def values(page, number):
    return [box.input_value() for box in row(page, number)]


def test_note_draft_is_edited_saved_reopened_and_confirmed(note_page):
    page, show, saved = note_page
    before = saved()["content"]
    first, second, third = before["agreed_actions"]
    # 받아쓴 기록이 글자 그대로 보인다
    assert values(page, 1) == [first["what"], first["who"], first["when"]]
    assert values(page, 3) == [third["what"], third["who"], third["when"]]
    assert page.get_by_text(before["sensitive_mentions"][0]["sentence"]).is_visible()
    assert "[object" not in page.locator("body").inner_text()

    # 첫 줄은 할 일만 고치고, 가운데 줄은 지우고, 새 줄은 할 일만 적는다
    row(page, 1)[0].fill("[TEST] 장보기에서 채소 두 가지 고르기")
    page.get_by_role("button", name="함께 정한 일 2 지우기").click()
    page.get_by_role("button", name="한 줄 더하기").click()
    row(page, 3)[0].fill("[TEST] 새로 적은 일")
    page.get_by_role("button", name="저장", exact=True).click()
    page.get_by_text("저장했어요. 아직 확정 전이에요.").wait_for()
    actions = [dict(first, what="[TEST] 장보기에서 채소 두 가지 고르기"), third,
               dict(what="[TEST] 새로 적은 일", who="미정", when="미정")]
    note = saved()
    assert note["status"] == "draft" and note["content"] == dict(before, agreed_actions=actions)
    assert note["ai_original"]["content"] == before

    # 다시 열어도 그대로고, 할 일만 비운 줄이 있으면 버리지 않고 막는다
    show()
    page.get_by_text("기록 초안을 확인하고 확정해 주세요").wait_for()
    assert [values(page, i) for i in (1, 2, 3)] == [[a["what"], a["who"], a["when"]] for a in actions]
    row(page, 2)[0].fill(" ")
    assert page.get_by_role("button", name="확정", exact=True).is_disabled()
    row(page, 2)[0].fill(third["what"])
    row(page, 3)[1].fill("교사")
    page.get_by_role("button", name="확정", exact=True).click()

    # 확정한 기록도 열리고 누가·언제가 보인다
    actions[2]["who"] = "교사"
    for again in (False, True):
        if again:
            show()
        page.get_by_text("확정함", exact=True).wait_for()
        body = page.locator("body").inner_text()
        assert "[object" not in body
        for action in actions:
            assert action["what"] in body and f"누가 {action['who']} · 언제 {action['when']}" in body
    assert saved()["status"] == "confirmed" and saved()["content"]["agreed_actions"] == actions


def test_director_inbox_opens_with_a_card_without_classroom(web):
    page, open_page, *_ = web
    card = dict(id=str(uuid4()), kind="rule_proposal", version=1, status="pending", status_label="확인 필요",
                title="[TEST] 답변 규칙 제안", classroom=None, request_id=None, request_type=None, assignee=None,
                risk_level=None, risk_category=None, check=None, parent_choice_count=None, due_at=None)
    page.route("**/cards?*", lambda r: r.fulfill(
        json=dict(items=[card], total=1, page=1, size=100, counts={}, type_counts={})))
    open_page("director", "/director/inbox")
    page.get_by_text("[TEST] 답변 규칙 제안").first.wait_for()
