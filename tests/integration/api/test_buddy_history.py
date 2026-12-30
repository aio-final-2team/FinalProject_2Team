"""[TEST] 보호자 '묻고 전하기'에서 출처를 보고 뒤로 오면 대화가 유지되고, 확인 카드는 되살아나지 않아요."""

from app.core.parent_ask import kst_today
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_buddy_ask import planner as planner, say
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour

URL = "http://localhost/parent/buddy"


def test_source_back_keeps_conversation(tour, planner):
    """[TEST] 일정 출처를 눌러 확인하고 뒤로 돌아와도 방금 나눈 대화가 그대로 남아 있어요."""
    page, seen = tour
    today = kst_today().isoformat()
    planner.plans["일정"] = {
        "look": [{"what": "calendar", "from": today, "to": today}],
        "send": None,
        "risk_level": "normal",
    }
    page.route(
        "**/api/v1/calendar**",
        lambda r: r.fulfill(
            json={
                "items": [
                    {
                        "date": today,
                        "end_date": today,
                        "title": "[TEST] 겨울 놀이 한마당",
                        "closed": False,
                        "kind": "event",
                        "document_title": "[TEST] 1월 안내",
                    }
                ],
                "closed_days": [],
                "checking": [],
            }
        ),
    )
    page.goto(URL)
    say(page, "[TEST] 오늘 원 일정 알려 줘")
    src = page.locator("a.src", has_text="[TEST] 겨울 놀이 한마당")
    src.wait_for()
    src.click()
    page.wait_for_url("**/parent/schedule**")
    page.get_by_role("heading", name="원 일정").wait_for()
    page.go_back()
    page.wait_for_url("**/parent/buddy**")
    page.locator(".bubble.me", has_text="[TEST] 오늘 원 일정 알려 줘").wait_for()
    page.locator("a.src", has_text="[TEST] 겨울 놀이 한마당").wait_for()
    assert not seen["console"] and not seen["http"], seen


def test_unsent_draft_card_does_not_revive_after_back(tour, planner):
    """[TEST] 보내기 전 확인 카드가 열린 채 다른 화면에 갔다가 뒤로 오면 카드가 되살아나지 않아요."""
    page, seen = tour
    planner.plans["여쭤볼게"] = {
        "look": [],
        "send": {"type": "inquiry", "date": None},
        "risk_level": "normal",
    }
    page.goto(URL)
    say(page, "[TEST] 선생님께 여쭤볼게 있어요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    page.goto("http://localhost/parent/home")
    page.go_back()
    page.wait_for_url("**/parent/buddy**")
    page.locator(".bubble.me", has_text="[TEST] 선생님께 여쭤볼게 있어요").wait_for()
    assert card.count() == 0, "[TEST] 확인 카드는 되살아나면 안 돼요"
    assert page.get_by_text("선생님께 이렇게 여쭤볼까요?").count() == 0
    assert not seen["console"] and not seen["http"], seen


def test_switch_child_and_restart_and_logout_isolate_history(tour, planner, client):
    """[TEST] 아이를 바꾸면 대화가 섞이지 않고, 새로 말하기와 로그아웃은 대화를 지워요."""
    page, seen = tour
    token = client.post(f"{BASE}/auth/login", json={"login_id": "parent01", "password": seed.DEMO_PASSWORD}).json()["access_token"]
    me = client.get(f"{BASE}/me", headers={"Authorization": f"Bearer {token}"}).json()
    second_id = "6a2e8de4-0869-4bff-85e2-bd61d036d18c"
    second = dict(me["children"][0], id=second_id, display_name="둘째")
    page.route("**/api/v1/me", lambda r: r.fulfill(json=dict(me, children=[*me["children"], second])))
    page.route(
        "**/api/v1/parent/ask",
        lambda r: r.fulfill(json={"source": "ai", "look": [], "send": None, "risk_level": "normal"})
        if (r.request.post_data_json or {}).get("child_id") == second_id
        else r.fallback(),
    )
    planner.plans["일정"] = {"look": [], "send": None, "risk_level": "normal"}
    planner.plans["가온"] = {"look": [], "send": {"type": "inquiry", "date": None}, "risk_level": "normal"}
    page.goto(URL)
    say(page, "[TEST] 첫째 일정 질문")
    page.get_by_role("button", name="둘째", exact=True).click()
    assert page.locator(".bubble.me", has_text="[TEST] 첫째 일정 질문").count() == 0
    say(page, "[TEST] 둘째만 한 질문")
    page.get_by_role("button", name=me["children"][0]["display_name"], exact=True).click()
    page.locator(".bubble.me", has_text="[TEST] 첫째 일정 질문").wait_for()
    assert page.locator(".bubble.me", has_text="[TEST] 둘째만 한 질문").count() == 0

    page.get_by_role("button", name="다른 내용 새로 말하기").click()
    assert page.locator(".bubble.me", has_text="[TEST] 첫째 일정 질문").count() == 0
    page.reload()
    assert page.locator(".bubble.me", has_text="[TEST] 첫째 일정 질문").count() == 0

    # 로그아웃 시 sessionStorage에서 buddy 키가 지워져야 해요.
    say(page, "[TEST] 로그아웃 전 질문")
    assert page.evaluate("Object.keys(sessionStorage).some(k => k.includes('buddy'))")
    page.goto("http://localhost/parent/all")
    page.get_by_role("button", name="로그아웃").click()
    page.wait_for_url("**/login")
    assert not page.evaluate("Object.keys(sessionStorage).some(k => k.includes('buddy'))")
    assert not seen["console"] and not seen["http"], seen
