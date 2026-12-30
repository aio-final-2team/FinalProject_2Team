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


def test_next_day_clears_history_and_urgent_call_and_account_switch(tour, planner, client):
    """[TEST] #6·#7·#11: 어제 대화 자동 초기화, 복원 대화 위 현재 요청 카드/새로 말하기 복귀, 긴급 전화 카드 유지, 로그아웃 없는 계정 전환 삭제를 확인해요."""
    from tests.integration.api.parent_confirm import send_button

    page, seen = tour
    planner.plans["피가"] = {
        "look": [],
        "send": {"type": "inquiry", "date": None},
        "risk_level": "urgent",
    }
    page.goto(URL)

    # #7: 어제 날짜로 저장된 대화를 넣고 새로고침하면 자동 초기화되고 추천 칩이 다시 보여요.
    page.evaluate(
        """() => {
          const u = JSON.parse(sessionStorage.getItem('yuchion.user') || '{}');
          const key = `yuchion.v2.buddy.${u.id}.${'""" + str(seed.CHILD) + """'}.main`;
          sessionStorage.setItem(key, JSON.stringify({
            date: '2020-01-01',
            turns: [{ id: 2, me: '[TEST] 어제 나눈 대화' }],
            used: ['meal'],
            said: ['[TEST] 어제 나눈 대화'],
            shown: [{ from: '2020-01-01', to: '2020-01-01' }],
          }));
        }"""
    )
    page.reload()
    page.get_by_role("group", name="자주 묻는 말").wait_for()
    assert page.locator(".bubble.me", has_text="[TEST] 어제 나눈 대화").count() == 0

    # #11: 긴급 요청을 보낸 뒤 다른 화면에 갔다가 돌아와도 '원에 전화하기' 카드가 남아 있어요.
    say(page, "[TEST] 아이가 넘어져서 피가 나요")
    card = page.get_by_role("region", name="보내기 전에 확인")
    card.wait_for()
    send_button(card).click()
    card.wait_for(state="detached")
    page.get_by_text("문의로 선생님께 전했어요").wait_for()
    page.get_by_text("원에 전화하기").first.wait_for()
    page.goto("http://localhost/parent/home")
    page.go_back()
    page.wait_for_url("**/parent/buddy**")
    page.get_by_text("원에 전화하기").first.wait_for()
    assert page.evaluate("Object.keys(sessionStorage).some(k => k.includes('yuchion.v2.buddy.'))")

    # #6: 대화가 있던 상태에서 '다른 내용 새로 말하기'를 누르면 진행 중인 현재 요청 카드가 돌아와요.
    page.get_by_role("button", name="다른 내용 새로 말하기").click()
    page.get_by_role("region", name="현재 보낸 요청").wait_for()

    # #11: 다시 대화를 남긴 뒤 로그아웃 없이 다른 보호자 계정(parent02)으로 세션 전환(acceptLogin)되면 이전 계정의 buddy 대화가 즉시 지워져요.
    planner.plans["전환"] = {"look": [], "send": None, "risk_level": "normal"}
    say(page, "[TEST] 전환 전 마지막 질문")
    page.wait_for_function("() => !document.querySelector('[aria-label=\"입력 중\"]')")
    assert page.evaluate("Object.keys(sessionStorage).some(k => k.includes('yuchion.v2.buddy.'))")
    other = client.post(f"{BASE}/auth/login", json={"login_id": "parent02", "password": seed.DEMO_PASSWORD}).json()
    page.evaluate(
        "(detail) => window.dispatchEvent(new CustomEvent('yuchion:session-refreshed', { detail }))",
        other,
    )
    page.wait_for_function("() => !Object.keys(sessionStorage).some(k => k.includes('yuchion.v2.buddy.'))")
    assert not seen["console"] and not seen["http"], seen
