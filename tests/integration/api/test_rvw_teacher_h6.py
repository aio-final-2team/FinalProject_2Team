"""[TEST] 교사 로그인부터 검토함, 받은함 예약까지 빌드한 웹에서 확인한다."""

import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from agents.compare.holds import classification
from app import backend
from app.core.db import transaction
from app.mock import agent_reviews, seed, store
from app.modules.consents import consents
from app.modules.orchestration import entry
from tests import fake_supervisor
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_a_review_api import URL
from tests.integration.api.test_consultations import book, choose, consultation_backend as consultation_backend
from tests.integration.api.test_mt_web_reviews import assert_review_reason, browser as browser, web as web
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_pr2fix_int import design_a as design_a


def chosen_consultation(client, parent, teacher, mode, monkeypatch):
    fake_supervisor.install(monkeypatch)
    body = (f"[TEST] {future_day()} 상담 희망 · {fake_supervisor.MARK} — 원 생활에 관해 선생님과 이야기하고 싶어요."
            "\n[TEST] 상담 신청 본문의 두 번째 줄은 검토함에 표시하지 않아요.")
    created = client.post(f"{BASE}/requests", headers=parent, json={
        "type": "consultation", "child_id": str(seed.CHILD), "body": body, "client_request_id": str(uuid4()),
    })
    assert created.status_code == 202
    rid = created.json()["request"]["id"]
    if mode == "db":
        # 이 시험의 DB 창구는 접수까지만 한다. 같은 요청의 실제 배정을 여기서 실행한다.
        monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
        monkeypatch.setenv("OPENAI_API_KEY", "[TEST]")
        assert entry.run_source("request", rid)
    url = f"{BASE}/requests/{rid}"
    slot = client.get(url, headers=parent).json()["consultation"]["slots"][0]
    assert choose(client, parent, rid, [slot]).status_code == 200
    inbox = client.get(f"{BASE}/cards?filter=uncertain&size=100", headers=teacher).json()["items"]
    card, = [c for c in inbox if c["request_id"] == rid and c["kind"] == "consult_slots"]
    if mode == "db":
        err(book(client, teacher, card["id"], slot, card["version"]), 409, "INVALID_TRANSITION")
    else:
        # mock은 H6 검토를 자동 생성하지 않는다. 같은 카드의 보류만 준비하고 실제 검토 API를 쓴다.
        stop = classification(card)
        key = agent_reviews.add(seed.ORG, seed.CLASS_STAR, seed.TEACHER, card["kind"], "consultation",
                                "consultation", "request", UUID(rid), {}, {stop.code: {"reason": stop.reason}})
        store.state().agent_reviews[key]["card_id"] = UUID(card["id"])
    return url, card, slot, body


@pytest.mark.parametrize("width", [390, 1280])
def test_teacher_reviews_then_books(web, consultation_backend, client, parent, teacher, monkeypatch, width):
    mode = consultation_backend
    if mode == "db":
        monkeypatch.setattr(backend, "consents", consents)
    url, card, slot, body = chosen_consultation(client, parent, teacher, mode, monkeypatch)
    page, _, writes, reads = web
    page.set_viewport_size({"width": width, "height": 844})
    cid = card["id"]
    card_url = f"{BASE}/cards/{cid}"
    inbox = f"/teacher/inbox/{cid}?filter=judge"

    def check_consultation(article):
        assert_review_reason(page, "AI 판단이 확실하지 않아 선생님 확인이 필요해요", "H6", "uncertain", body,
                             body.split("\n")[1], fake_supervisor.REASON)
        assert card["title"] == body.split("\n")[0][:40] and card["child_name"] and card["requester_name"]
        heading = f'{card["child_name"]} · {card["requester_name"]} — {card["title"]}'
        assert article.get_by_role("heading").text_content() == heading
        assert page.locator('button[aria-current="true"] b').text_content() == heading
        assert article.get_by_role("link").get_attribute("href") == inbox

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

    def capture(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if mode == "mock" and (directory := os.getenv("REVIEW_SHOTS")):
            page.evaluate("document.fonts.ready")
            page.screenshot(path=Path(directory) / f"{width}-{name}.png", animations="disabled")

    for path in (f"{BASE}/auth/login", f"{BASE}/cards**", url):
        page.route("http://localhost" + path, forward)
    page.goto("http://localhost/login")
    with page.expect_response("**/auth/login") as login:
        page.get_by_role("button", name="선생님으로").click()
    assert login.value.status == 200
    page.wait_for_url("**/teacher/home")
    page.get_by_role("navigation", name="주 메뉴").wait_for()
    menu = page.get_by_role("link", name="검토함", exact=True)
    assert menu.is_visible(), "교사 홈에 검토함 진입점 없음"
    menu.click()
    page.wait_for_url("**/teacher/reviews")
    article = page.get_by_role("article")
    check_consultation(article)
    capture("1-review")
    if mode == "mock" or width == 1280:
        article.get_by_role("link", name="받은함에서 보기").click()
        page.wait_for_url("http://localhost" + inbox)
        assert page.locator('[role=tab][aria-selected=true]').inner_text().startswith("판단 필요")
        resume = page.get_by_role("link", name="검토함에서 상담 확인하기")
        resume.wait_for()
        assert not page.get_by_role("button", name="확정하기").count()
        resume.click()
        check_consultation(article)
    before = len(reads)
    with page.expect_response("**/staff/reviews/*/decisions") as decision:
        article.get_by_role("button", name="검토 확인").click()
    assert decision.value.status == 200
    page.get_by_text("검토를 확인했어요", exact=True).wait_for()
    assert len(reads) > before and "page=1&size=100" in reads
    assert len(writes) == 1
    method, path, payload = writes[0]
    assert method == "POST" and path.startswith(URL + "/") and path.endswith("/decisions")
    assert payload == {"version": 1, "action": "confirm"}
    assert not client.get(url, headers=parent).json()["consultation"]["booking"]
    if mode == "db":
        with transaction() as conn:
            event, = conn.scalars(text("""
                SELECT detail FROM events WHERE action='checked' AND detail->>'review_id'=:key AND actor_id=:teacher
            """), dict(key=path.split("/")[-2], teacher=seed.TEACHER))
            assert event["review_action"] == "confirm" and body not in str(event)
            assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE code='H6'")) == seed.TEACHER
    else:
        assert body not in str(store.state().agent_reviews[UUID(path.split("/")[-2])]["decisions"])

    to_card = page.get_by_role("link", name="상담 시간 확인하기")
    assert to_card.get_attribute("href") == inbox
    if mode == "db" and width == 390:
        # 검토함에서 바로 가지 않고 받은함 목록을 다시 열어도 같은 카드가 확정 가능하다.
        page.get_by_role("navigation").get_by_role("link", name="받은함").click()
        page.get_by_role("tab", name="판단 필요").click()
        page.locator(f'a[href^="/teacher/inbox/{cid}"]').click()
    else:
        to_card.click()
        page.wait_for_url("http://localhost" + inbox)
    page.get_by_role("radio").wait_for()
    confirm = page.get_by_role("button", name="확정하기", exact=True)
    page.get_by_text("검토 상태를 확인하고 있어요").wait_for(state="hidden")
    assert confirm.is_visible(), "H6 확인 뒤 받은함에 상담 확정 버튼 없음"
    assert not page.get_by_role("button", name="일반으로").count()
    assert not page.get_by_text("직접 답을 써 주세요").count(), "상담 확정 화면에 답장 작성 안내가 표시됨"
    assert not page.get_by_text("검사 AI가 이 초안을").count()
    page.get_by_text("검토를 확인했어요", exact=True).wait_for(state="hidden")
    confirm.click()
    dialog = page.get_by_role("dialog", name="이 시간으로 확정할까요?")
    dialog.wait_for()
    capture("2-confirm")
    with page.expect_response("**/cards/*/bookings") as booked:
        dialog.get_by_role("button", name="확정하기").click()
    assert booked.value.status == 200
    page.get_by_text("상담을 확정했어요", exact=True).wait_for()
    page.get_by_role("region", name="확정된 상담").wait_for()
    dialog.wait_for(state="hidden")
    capture("3-booked")
    assert writes[1:] == [("POST", card_url + "/bookings", {"version": card["version"], "slot_id": slot["id"]})]
    result = client.get(url, headers=parent).json()
    assert result["request"]["status_label"] == "예약 확정"
    assert result["consultation"]["booking"]["period"] == slot["period"]
    if mode == "db":
        with transaction() as conn:
            saved, = conn.execute(text("""
                SELECT slot_id,confirmed_by FROM consultation_bookings WHERE request_id=:id AND status='confirmed'
            """), {"id": card["request_id"]})
            assert tuple(saved) == (slot["id"], seed.TEACHER)
