"""[TEST] 담임이 원장님께 올린 글은 지시가 온 뒤에만 답장 칸이 열린다. npm run build 뒤 Playwright로 연다."""

from urllib.parse import urlsplit

import pytest

from app.mock import seed
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_cards import BASE, auth


@pytest.fixture
def client(db_client):
    return db_client


def test_reply_opens_after_director_instruction(web, client, seeded_db):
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
    rid, (cid,), _ = prepare(seeded_db)
    assert decide(client, cid, "escalate").status_code == 200
    # 화면이 답장 칸을 닫는 까닭: 지시가 오기 전에는 서버가 답을 막는다.
    version = client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER)).json()["card"]["version"]
    blocked = decide(client, cid, "edit_approve", version, edited_content={"text": "[TEST] 답"})
    assert blocked.status_code == 409, blocked.text

    open_page("teacher", f"/teacher/inbox/{cid}")
    bar = page.locator(".bbar")
    bar.get_by_text("원장님 지시를 기다리고 있어요").wait_for()
    assert page.get_by_label("답장 내용").count() == 0
    assert bar.get_by_role("button").count() == 0

    cards = client.get(f"{BASE}/cards?size=100", headers=auth(seed.DIRECTOR)).json()["items"]
    report, = [c for c in cards if c["request_id"] == str(rid) and c["kind"] == "director_report"]
    done = client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                       json={"version": report["version"], "instruction": "[TEST] 날짜를 같이 적어 주세요"})
    assert done.status_code == 200, done.text

    page.reload()
    page.get_by_text("[TEST] 날짜를 같이 적어 주세요").wait_for()
    with page.expect_response(lambda r: r.url.endswith("/decisions")) as sent:
        bar.get_by_role("button", name="보내기", exact=True).click()
    assert sent.value.status == 200
    page.get_by_text("보호자에게 보냈어요", exact=True).wait_for()
