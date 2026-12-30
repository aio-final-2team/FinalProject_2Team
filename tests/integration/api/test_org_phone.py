"""[TEST] 원장이 적은 원 전화번호로 보호자가 바로 전화하고, 없으면 어디서 찾을지 알려 줘요."""
from pathlib import Path
from uuid import UUID

import pytest

from app import backend
from app.mock import store
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_cards import create
from tests.integration.api.test_buddy_ask import planner as planner, say
from tests.integration.api.test_day_note_screens import day as day
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_parent_tour import tour as tour

PHONE = "02-1234-5678"  # [TEST] 가상 번호
SHOTS = Path(__file__).resolve().parents[3] / "Docs/QA/assets/화면/2026-12-30_원_전화번호"
both = pytest.mark.parametrize("width", [390, 1280])


def shot(page, name, width):
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.wait_for_timeout(500)
    page.screenshot(path=str(SHOTS / f"{name}_{width}.png"))


@pytest.mark.parametrize("mode", ["mock", "db"])
def test_director_writes_the_number_and_everyone_in_the_center_sees_it(client, parent, teacher, director, monkeypatch, request, mode):
    if mode == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.accounts import accounts, onboarding
        for name, module in (("users", users), ("accounts", accounts), ("onboarding", onboarding)):
            monkeypatch.setattr(backend, name, module)
    seen = lambda who: client.get(f"{BASE}/me", headers=who).json()["org_phone"]
    save = lambda who, phone: client.put(f"{BASE}/organization/phone", headers=who, json={"phone": phone})
    assert seen(parent) is None
    assert save(director, PHONE).json() == {"phone": PHONE}
    assert [seen(who) for who in (parent, teacher, director)] == [PHONE] * 3
    err(save(teacher, PHONE), 403, "FORBIDDEN_ROLE")
    for wrong in ("원 대표번호", "119", "", "02-1234-56789"):
        err(save(director, wrong), 422, "VALIDATION_FAILED")
    assert seen(parent) == PHONE
    for good in ("031-123-4567", "0212345678", "1588-1234", "0507-1234-5678", None):
        assert save(director, good).status_code == 200 and seen(parent) == good


@both
def test_director_adds_the_number_below_urgent_work(day, client, director, parent, width):
    from playwright.sync_api import expect
    page, open_page, _ = day
    page.set_viewport_size(dict(width=width, height=900))
    open_page("director", "/director/overview")
    ask = page.get_by_role("link", name="원 전화번호를 적어 주세요")
    expect(ask).to_be_visible()
    shot(page, "원장_현황", width)
    assert ask.bounding_box()["y"] > page.get_by_text("처리 기한 지남", exact=True).bounding_box()["y"]
    ask.click()
    field = page.get_by_label("원 전화번호")
    field.fill("대표번호")
    save = page.get_by_role("button", name="저장", exact=True)
    save.click()
    expect(page.get_by_role("alert")).to_contain_text("전화번호를 다시 확인해 주세요")
    field.fill(PHONE)
    save.click()
    expect(page.get_by_text("원 전화번호를 저장했어요", exact=True)).to_be_visible()
    shot(page, "원장_적기", width)
    open_page("director", "/director/overview")
    expect(page.get_by_text("처리 기한 지남", exact=True)).to_be_visible()
    expect(ask).to_have_count(0)
    assert client.get(f"{BASE}/me", headers=parent).json()["org_phone"] == PHONE


@both
def test_parent_finds_the_phone_in_all_schedule_and_urgent_answer(tour, planner, client, director, width):
    from playwright.sync_api import expect
    page, _ = tour
    page.set_viewport_size(dict(width=width, height=900))
    row = page.get_by_role("link", name="원에 전화하기")
    page.goto("http://localhost/parent/all")
    expect(row).to_contain_text("아직 원 전화번호가 없어요. 가정통신문에 적힌 번호를 봐 주세요.")
    expect(row).to_have_attribute("href", "/parent/all/docs")
    row.scroll_into_view_if_needed()
    shot(page, "보호자_번호_없음", width)
    assert client.put(f"{BASE}/organization/phone", headers=director, json={"phone": PHONE}).status_code == 200
    page.goto("http://localhost/parent/all")
    for word in ("전화", "연락", "대표번호"):
        page.get_by_label("기능 찾기").fill(word)
        expect(row).to_contain_text(PHONE)
        expect(row).to_have_attribute("href", "tel:0212345678")
    shot(page, "보호자_찾기", width)
    page.goto("http://localhost/parent/schedule")
    expect(row).to_have_attribute("href", "tel:0212345678")
    planner.plans["열이 나요"] = {"look": [], "send": {"type": "inquiry", "date": None}, "risk_level": "urgent"}
    planner.plans["준비물"] = {"look": [], "send": {"type": "inquiry", "date": None}, "risk_level": "normal"}
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 준비물을 여쭤봐 주세요")
    page.get_by_role("region", name="보내기 전에 확인").wait_for()
    expect(row).to_have_count(0)  # 급하지 않은 글에는 전화하라고 하지 않아요.
    page.goto("http://localhost/parent/buddy")
    say(page, "[TEST] 등에 뭐가 나고 열이 나요")
    page.get_by_role("region", name="보내기 전에 확인").wait_for()
    expect(row).to_have_attribute("href", "tel:0212345678")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    shot(page, "보호자_급한_글", width)


def test_urgent_post_waiting_for_an_answer_says_call_first(tour, client, parent, teacher, director):
    """급한 글이 답을 기다리는 동안 요청 탭은 "따로 하실 일은 없어요" 대신 전화하라고 해요."""
    from playwright.sync_api import expect
    page, _ = tour
    assert client.put(f"{BASE}/organization/phone", headers=director, json={"phone": PHONE}).status_code == 200
    for r in store.state().requests.values():  # 모의 원에 원래 있던 급한 글은 이 시험에서 빼요.
        r.risk_level = r.urgency = None
    rid, _ = create(client, parent, teacher, type="inquiry", body="[TEST] 땅콩을 먹고 숨쉬기 힘들어해요")
    page.goto("http://localhost/parent/requests")
    call, idle = page.get_by_text("급한 일이면 답을 기다리지 말고 전화해 주세요"), page.get_by_text("따로 하실 일은 없어요")
    expect(idle).to_have_count(0)
    expect(page.get_by_text("선생님께 전했어요. 급한 일이면 바로 전화해 주세요.", exact=True)).to_be_visible()
    expect(call).to_have_count(0)
    store.state().requests[UUID(rid)].risk_level = "urgent"
    shown = {r["id"]: r["urgent"] for r in client.get(f"{BASE}/requests?size=100", headers=parent).json()["items"]}
    assert shown.pop(rid) and not any(shown.values())
    page.reload()
    expect(call).to_be_visible()
    expect(idle).to_have_count(0)
    row = page.get_by_role("link", name="원에 전화하기")
    expect(row).to_have_attribute("href", "tel:0212345678")
    assert row.bounding_box()["y"] < page.get_by_text("땅콩을 먹고 숨쉬기").first.bounding_box()["y"]
    for width in (1280, 390):
        page.set_viewport_size(dict(width=width, height=900))
        expect(row).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        shot(page, "보호자_요청_급한_글", width)
