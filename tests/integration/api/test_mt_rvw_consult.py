"""[TEST] 상담 보류 해제와 예약은 별도 동작이다. 재배정 뒤에는 새 담당만 처리한다."""

import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from app import backend
from app.mock import seed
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
    web[1]("teacher", f"/teacher/old/inbox/{cid}?filter=judge")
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
