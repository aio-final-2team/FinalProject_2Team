"""[TEST] 나머지를 알려 드리기로 하고 보낸 문의는 글 화면에 마무리 단추가 남는다. npm run build 뒤 Playwright로 연다."""

import json
from urllib.parse import urlsplit

import pytest
from sqlalchemy import text

from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_reply_carry import SHOES, Planner, _open_cards, _say, _send, promised as promised


@pytest.fixture
def client(db_client):
    return db_client


@pytest.fixture
def opened(web, client):
    """화면의 API 요청을 시험 서버로 이어요."""
    page, open_page, *_ = web

    def api(route):
        req = route.request
        url = urlsplit(req.url)
        if url.path.endswith("/telemetry/screens"):
            return route.fulfill(status=204)
        res = client.request(req.method, f"{url.path}?{url.query}", content=req.post_data, headers={
            "Authorization": req.headers.get("authorization", ""), "Content-Type": "application/json"})
        return route.fulfill(status=res.status_code, body=res.content, content_type="application/json")

    page.route("**/api/v1/**", api)
    return page, open_page


def test_promised_reply_shows_wrap_up(opened, client, seeded_db):
    page, open_page = opened
    _, (cid,), _ = prepare(seeded_db)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET draft=draft||CAST(:d AS jsonb) WHERE id=:id"), dict(id=cid, d=json.dumps(
            dict(text="[TEST] 점심은 카레예요. 간식은 선생님이 확인한 뒤 알려 드릴게요.", partial=True))))
    assert decide(client, cid, "approve", 1).status_code == 200
    open_page("teacher", f"/teacher/inbox/{cid}")
    page.get_by_text("알려 드린 뒤 마무리해 주세요").wait_for()
    page.locator(".bbar").get_by_role("button", name="이유 남기고 처리 완료").wait_for()


def test_passed_over_card_leads_to_the_new_card(promised, opened, client, seeded_db):
    """보호자가 이어 써서 물러난 카드를 옛 알림으로 열면 마무리 단추 대신 새 카드로 가는 길이 보여요."""
    page, open_page = opened
    rid, old = promised
    _say(client, seeded_db, rid, Planner(SHOES))
    left, shoes = _open_cards(seeded_db, rid)
    _send(client, shoes, "[TEST] 실내화 챙겨 주세요.")
    _send(client, left, "[TEST] 9시에 출발해요.")
    open_page("teacher", f"/teacher/inbox/{old['id']}")
    page.get_by_text("보호자가 이어 써서 새 카드에서 이어 답해요").wait_for()
    assert page.get_by_text("처리 완료").count() == 0
    page.locator(".bbar").get_by_role("link", name="새 카드 보기").click()
    page.wait_for_url(f"**/teacher/inbox/{left['id']}")
