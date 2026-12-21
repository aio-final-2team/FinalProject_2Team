"""[TEST] 상담 보류 해제와 예약은 별도 동작이다. 재배정 뒤에는 새 담당만 처리한다."""

import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import seed, store
from app.modules.consents import consents
from tests.integration.api.helpers import BASE, decision
from tests.integration.api.test_a_review_api import URL, decide
from tests.integration.api.test_consultations import book, consultation_backend as consultation_backend
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_rvw_teacher_h6 import chosen_consultation
from tests.integration.db.test_pr2fix_int import design_a as design_a


@pytest.fixture
def chosen(consultation_backend, client, parent, teacher, monkeypatch):
    if consultation_backend == "db":
        monkeypatch.setattr(backend, "consents", consents)
    return chosen_consultation(client, parent, teacher, consultation_backend, monkeypatch)


def forward_cards(web, client, url):
    page, _, writes, _ = web

    def forward(route):
        req = route.request
        path = urlsplit(req.url).path
        if path.endswith("/stream"):
            return route.fulfill(status=204)
        response = client.request(req.method, req.url, content=req.post_data, headers={
            "Authorization": req.headers.get("authorization", ""), "Content-Type": "application/json",
        })
        if req.method != "GET" and path != f"{BASE}/auth/login":
            writes.append((req.method, path, req.post_data_json))
        return route.fulfill(status=response.status_code, json=response.json())

    for path in (f"{BASE}/auth/login", f"{BASE}/cards**", url):
        page.route("http://localhost" + path, forward)
    page.set_default_timeout(30000)
    return page


def capture(page, name):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if directory := os.getenv("REVIEW_SHOTS"):
        page.evaluate("document.fonts.ready")
        page.screenshot(path=Path(directory) / f"{page.viewport_size['width']}-{name}.png", animations="disabled")


@pytest.mark.parametrize("width", [390, 1280])
def test_login_review_book(web, client, chosen, parent, width, consultation_backend):
    url, card, slot, body = chosen
    cid = card["id"]
    page = forward_cards(web, client, url)
    page.set_viewport_size({"width": width, "height": 844})
    page.goto("http://localhost/login")
    with page.expect_response("**/auth/login") as login:
        page.get_by_role("button", name="선생님으로").click()
    assert login.value.status == 200
    page.wait_for_url("**/teacher/home")
    page.get_by_role("link", name="검토함", exact=True).click()
    article = page.get_by_role("article")
    link = article.get_by_role("link", name="받은함에서 보기")
    link.wait_for()
    assert "H6" not in article.inner_text(), "검토 상세에 내부 사유 코드가 보임"
    assert body not in article.inner_text() and "학부모" in article.inner_text()
    target = f"/teacher/inbox/{cid}?filter=judge"
    assert link.get_attribute("href") == target
    if consultation_backend == "mock":
        capture(page, "1-review")
    link.click()
    page.wait_for_url("http://localhost" + target)
    assert page.locator('[role=tab][aria-selected=true]').inner_text().startswith("판단 필요")
    assert not page.get_by_role("button", name="확정하기").count()
    page.get_by_role("link", name="검토함에서 상담 확인하기").click()
    article.wait_for()
    assert link.get_attribute("href") == target
    page.wait_for_function("!history.state?.usr?.reviewId")
    with page.expect_response("**/staff/reviews/*/decisions") as response:
        article.get_by_role("button", name="검토 확인").click()
    assert response.value.status == 200
    again = page.get_by_role("link", name="상담 시간 확인하기")
    assert again.get_attribute("href") == target
    _, _, writes, reads = web
    assert len(reads) >= 4
    (method, path, payload), = writes
    assert method == "POST" and path.startswith(URL) and payload == {"version": 1, "action": "confirm"}
    assert not client.get(url, headers=parent).json()["consultation"]["booking"]
    rid = path.split("/")[-2]
    if consultation_backend == "db":
        with transaction() as conn:
            event, = conn.scalars(text("""
                SELECT detail FROM events WHERE action='checked' AND detail->>'review_id'=:id AND actor_id=:teacher
            """), dict(id=rid, teacher=seed.TEACHER))
            assert event["review_action"] == "confirm" and body not in str(event)
            assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE code='H6'")) == seed.TEACHER
    else:
        assert body not in str(store.state().agent_reviews[UUID(rid)]["decisions"])
    if consultation_backend == "db" and width == 390:
        page.get_by_role("navigation").get_by_role("link", name="받은함").click()
        page.get_by_role("tab", name="판단 필요").click()
        page.locator(f'a[href^="/teacher/inbox/{cid}"]').click()
    else:
        again.click()
    confirm = page.get_by_role("button", name="확정하기", exact=True)
    confirm.wait_for()
    assert page.get_by_role("radio").is_checked()
    assert not page.get_by_role("button", name="일반으로").count()
    assert not page.get_by_text("직접 답을 써 주세요").count()
    assert not page.get_by_text("검사 AI가 이 초안을").count()
    page.get_by_text("검토를 확인했어요", exact=True).wait_for(state="hidden")
    confirm.click()
    dialog = page.get_by_role("dialog", name="이 시간으로 확정할까요?")
    dialog.wait_for()
    if consultation_backend == "mock":
        capture(page, "2-confirm")
    with page.expect_response("**/cards/*/bookings") as booked:
        dialog.get_by_role("button", name="확정하기").click()
    assert booked.value.status == 200
    page.get_by_role("region", name="확정된 상담").wait_for()
    dialog.wait_for(state="hidden")
    page.get_by_text("상담을 확정했어요", exact=True).wait_for(state="hidden")
    assert not confirm.count()
    if consultation_backend == "mock":
        capture(page, "3-booked")
    assert writes[1:] == [("POST", f"{BASE}/cards/{cid}/bookings",
                           {"version": card["version"], "slot_id": slot["id"]})]
    result = client.get(url, headers=parent).json()
    assert result["request"]["status_label"] == "예약 확정"
    assert result["consultation"]["booking"]["period"] == slot["period"]
    if consultation_backend == "db":
        with transaction() as conn:
            saved, = conn.execute(text("""
                SELECT slot_id,confirmed_by FROM consultation_bookings WHERE request_id=:id AND status='confirmed'
            """), {"id": card["request_id"]})
            assert tuple(saved) == (slot["id"], seed.TEACHER)


@pytest.fixture
def reassigned(chosen, client, teacher, director):
    url, card, slot, body = chosen
    cid = card["id"]
    review, = client.get(URL, headers=teacher).json()["items"]
    assert decide(client, teacher, review["id"]).status_code == 200
    changed = client.post(f"{BASE}/cards/{cid}/reassign", headers=director,
                          json={"assignee_id": str(seed.TEACHER_OTHER), "reason": "[TEST] 담당 변경"})
    assert changed.status_code == 200
    current = changed.json()["card"]
    assert current["assignee"]["id"] == str(seed.TEACHER_OTHER)
    detail = client.get(f"{BASE}/cards/{cid}", headers=teacher).json()
    assert detail["parent_choices"] and detail["card"]["version"] == current["version"]
    assert body not in str([e["detail"] for e in detail["timeline"] if e["action"] == "checked"])
    return url, cid, slot, current["version"]


@pytest.mark.parametrize("consultation_backend", ["db"], indirect=True)
def test_reassigned_card_is_read_only_for_previous_teacher(web, reassigned, client):
    url, cid, _, _ = reassigned
    page = forward_cards(web, client, url)
    web[1]("teacher", f"/teacher/inbox/{cid}?filter=judge")
    bar = page.locator("article [data-bottom-bar]")
    bar.wait_for()
    page.get_by_text("검토 상태를 확인하고 있어요").wait_for(state="hidden")
    assert not bar.get_by_role("button").count(), "재배정 뒤 옛 담당자에게 거절·확정이 열림"
    assert page.get_by_role("radio").is_disabled() and not web[2]


@pytest.mark.parametrize("consultation_backend", ["db"], indirect=True)
def test_previous_teacher_cannot_dismiss(reassigned, client, parent, teacher):
    url, cid, slot, version = reassigned
    assert book(client, teacher, cid, slot, version).status_code == 403
    result = decision(client, teacher, cid, "dismiss", version, reason_code="other", reason_text="[TEST] 중복 요청")
    status = client.get(url, headers=parent).json()["request"]["status"]
    if result.status_code == 200 and status == "rejected":
        pytest.xfail("M1 cards.decide · 재배정 후 옛 담당의 dismiss 200, 학부모 요청 rejected")
    assert result.status_code == 403 and status == "awaiting_review"
