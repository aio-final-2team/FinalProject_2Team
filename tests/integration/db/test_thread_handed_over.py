"""[TEST] 원장님이 담당을 바꾼 글은 옛 담임 화면에 답장 칸이 없다. npm run build 뒤 Playwright로 연다."""

from urllib.parse import urlsplit

import pytest

from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.db.test_a_decisions import prepare
from tests.integration.db.test_pr2fix_a import reassign


@pytest.fixture
def client(db_client):
    return db_client


def test_old_teacher_sees_new_owner_instead_of_reply_box(web, client, seeded_db):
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
    reassign(client, cid)
    open_page("teacher", f"/teacher/inbox/{cid}")
    bar = page.locator(".bbar")
    bar.get_by_text("선생님이 답하는 글이에요").wait_for()
    assert page.get_by_label("답장 내용").count() == 0
    assert bar.get_by_role("button").count() == 0
    bar.get_by_text("원장님이 담당을 바꿨어요").wait_for()
