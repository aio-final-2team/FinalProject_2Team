"""[TEST] 긴급 원장 보고를 API와 실제 웹 받은함에서 찾고 읽어요."""
from urllib.parse import urlsplit

from tests.integration.api.helpers import BASE
from tests.integration.api.test_complaints import complaint_backend, create, cards  # noqa: F401
from tests.integration.api.test_mt_web_reviews import browser, web  # noqa: F401


def test_urgent_report_visible_in_teacher_review_without_decision(
        client, parent, teacher, director, complaint_backend, web):  # noqa: F811
    rid = create(client, parent, body="[TEST] 아이가 다쳤어요", kind="inquiry")
    report = cards(client, director, rid)["director_report"]
    for actor in (teacher, director):
        result = client.get(BASE + "/cards?filter=needs_review&size=100", headers=actor).json()
        assert report["id"] in {item["id"] for item in result["items"]}
        if actor == teacher:
            teacher_total = result["total"]
    assert client.post(f"{BASE}/cards/{report['id']}/instructions", headers=teacher,
                       json=dict(version=1, instruction="[TEST] 권한 확인")).status_code == 403
    page, open_page, writes, _ = web
    page.set_default_timeout(30000)

    def api(route):
        req = route.request
        url = urlsplit(req.url)
        if url.path.endswith(("/stream", "/telemetry/screens")):
            return route.fulfill(status=204)
        response = client.request(req.method, url.path + "?" + url.query, content=req.post_data,
                                  headers={"Authorization": req.headers.get("authorization", ""),
                                           "Content-Type": "application/json"})
        return route.fulfill(status=response.status_code, json=response.json())

    page.route("**/api/v1/**", api)
    open_page("teacher", f"/teacher/inbox/{report['id']}")
    page.get_by_text("원장님께", exact=False).first.wait_for()
    assert not page.get_by_role("button", name="보내기", exact=True).count()
    assert not writes


def test_reply_and_report_remain_available_in_api(
        client, parent, teacher, director, complaint_backend):  # noqa: F811
    for _ in range(3):
        rid = create(client, parent)
    pair = cards(client, director, rid)
    assert set(pair) == {"reply_draft", "director_report"}
    from uuid import UUID
    from app.mock import store
    from app.core.db import transaction
    from sqlalchemy import text
    # 목록 중복 계약을 두 카드가 같은 상태 탭에 속한 저장본으로 확인한다.
    if complaint_backend == "mock":
        store.state().requests[UUID(rid)].status = "awaiting_review"
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET status='awaiting_review' WHERE id=:id"), dict(id=rid))
    result = client.get(BASE + "/cards?filter=needs_review&size=100", headers=teacher).json()
    rows = result["items"]
    assert {c["id"] for c in pair.values()} <= {row["id"] for row in rows}
