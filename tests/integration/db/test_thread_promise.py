"""[TEST] 나머지를 알려 드리기로 하고 보낸 문의는 글 화면에 마무리 단추가 남는다. npm run build 뒤 Playwright로 연다."""

import json
from urllib.parse import urlsplit

import pytest
from sqlalchemy import text

from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.db.test_a_decisions import decide, prepare


@pytest.fixture
def client(db_client):
    return db_client


def test_promised_reply_shows_wrap_up(web, client, seeded_db):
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
    _, (cid,), _ = prepare(seeded_db)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET draft=draft||CAST(:d AS jsonb) WHERE id=:id"), dict(id=cid, d=json.dumps(
            dict(text="[TEST] 점심은 카레예요. 간식은 선생님이 확인한 뒤 알려 드릴게요.", partial=True))))
    assert decide(client, cid, "approve", 1).status_code == 200
    open_page("teacher", f"/teacher/inbox/{cid}")
    page.get_by_text("알려 드린 뒤 마무리해 주세요").wait_for()
    page.locator(".bbar").get_by_role("button", name="이유 남기고 처리 완료").wait_for()
