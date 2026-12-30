"""[TEST] 댓글 화면: 답글은 그 댓글 밑에, 하트는 바로, 알림은 그 글로."""
import json
import re

import pytest

from app import backend
from app.core.auth import issue_token
from app.mock import seed
from tests.integration.api.notification_clock import notification_daytime as notification_daytime
from tests.integration.api.helpers import BASE
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour

CLASS = f"{BASE}/classrooms/{seed.CLASS_STAR}"


def sign(login):
    uid = next(u["id"] for u in [*seed.USERS, seed.NEIGHBORHOOD_USER] if u["login_id"] == login)
    return {"Authorization": "Bearer " + issue_token(backend.users.get_user(uid))}


def write(client, login, post, body, to=None):
    response = client.post(f"{BASE}/posts/{post}/comments", headers=sign(login),
                           json={"body": body, **({"reply_to": to} if to else {})})
    assert response.status_code == 201, response.text
    return response.json()["comment"]["id"]


def act_as(page, client, login):
    session = client.post(f"{BASE}/auth/login", json={"login_id": login, "password": seed.DEMO_PASSWORD}).json()
    page.add_init_script(f"sessionStorage.setItem('yuchion.user', JSON.stringify({json.dumps(session['user'])}));"
                         f"sessionStorage.setItem('yuchion.token', {json.dumps(session['access_token'])});")


@pytest.fixture
def talk(tour, client):
    """하늘이 보호자의 우리 반 글. 지아 보호자 댓글에 답글 셋, 새봄 보호자 댓글엔 답글이 없어요."""
    if backend.feed.__name__ != "app.mock.feed":
        pytest.skip("모의 자료에서만 봐요")
    post = client.post(CLASS + "/posts", headers=sign("parent01"), files=[("body", (None, "주말에 놀이터 갈 분 계세요?")), ("child_ids", (None, "[]"))])
    assert post.status_code == 201, post.text
    post = post.json()["post"]["id"]
    first = write(client, "parent-c4-12", post, "저희 토요일 오전에 가려고요!")
    one = write(client, "parent-c4-01", post, "저희도 그때 갈게요.", first)
    write(client, "parent-c4-12", post, "좋아요, 10시쯤 봬요.", one)
    write(client, "parent-c4-13", post, "저희는 다음 주에 갈게요.", first)
    last = write(client, "parent-c4-07", post, "미끄럼틀 공사는 끝났나요?")
    return tour[0], post, first, last


def opened(page, post):
    page.goto(f"http://localhost/parent/feed?post={post}")
    page.get_by_text("저희 토요일 오전에 가려고요!").wait_for()
    return page.locator(".cmt")


def test_reply_lands_under_its_comment(talk):
    page, post, first, last = talk
    box = opened(page, post)
    assert box.get_by_text("좋아요, 10시쯤 봬요.").count() == 0  # 답글 셋은 접혀 있어요.
    box.get_by_role("button", name="답글 3개 보기").click()
    box.get_by_text("가온 보호자", exact=True).nth(1).wait_for()  # 답글에 단 답글은 받은 사람 이름이 앞에 보여요.
    item = box.locator(f'[data-id="{last}"]')
    item.get_by_role("button", name="답글 달기").click()
    box.get_by_text("새봄 보호자님에게 답글").wait_for()
    box.get_by_label("답글 쓰기").fill("[TEST] 어제 끝났어요")
    box.get_by_role("button", name="올리기").click()
    thread = box.locator(".cmt-l>li").filter(has=page.locator(f'[data-id="{last}"]'))
    thread.locator(".cmt-r").get_by_text("[TEST] 어제 끝났어요").wait_for()
    assert box.get_by_label("댓글 쓰기").input_value() == ""
    page.get_by_role("button", name="댓글 6개").wait_for()


def test_heart_changes_at_once_and_comes_back_on_failure(talk):
    page, post, first, _ = talk
    heart = opened(page, post).locator(f'[data-id="{first}"] .cmt-like')
    heart.click()
    page.wait_for_function("e => e.getAttribute('aria-pressed') === 'true' && e.innerText.trim() === '1'", arg=heart.element_handle())
    page.route("**/api/v1/comments/*/like", lambda r: r.fulfill(status=500, json={"error": {"code": "INTERNAL_ERROR"}}))
    heart.click()
    page.get_by_text("좋아요를 저장하지 못했어요").wait_for()
    assert heart.get_attribute("aria-pressed") == "true" and heart.inner_text().strip() == "1"


def test_quick_double_press_saves_one_comment(talk, client):
    page, post, first, _ = talk
    box = opened(page, post)
    twice = "b => { b.click(); b.click(); }"
    before = client.get(f"{BASE}/posts/{post}/comments", headers=sign("parent01")).json()["total"]
    box.get_by_label("댓글 쓰기").fill("[TEST] 한 번만 올라가요")
    box.get_by_role("button", name="올리기").evaluate(twice)
    box.get_by_text("[TEST] 한 번만 올라가요").wait_for()
    box.locator(f'[data-id="{first}"]').get_by_role("button", name="답글 달기").click()
    # 저장에 실패하면 쓴 글이 남고, 다시 누르면 올라가요.
    page.route("**/api/v1/posts/*/comments", lambda r: r.fulfill(status=500, json={"error": {"code": "INTERNAL_ERROR"}}) if r.request.method == "POST" else r.fallback(), times=1)
    box.get_by_label("답글 쓰기").fill("[TEST] 답글도 한 번만")
    box.get_by_role("button", name="올리기").click()
    page.get_by_text("댓글을 올리지 못했어요. 쓴 글은 그대로 있어요.").wait_for()
    box.get_by_role("button", name="올리기").evaluate(twice)
    box.get_by_text("[TEST] 답글도 한 번만").wait_for()
    page.wait_for_timeout(500)
    rows = client.get(f"{BASE}/posts/{post}/comments?size=100", headers=sign("parent01")).json()
    assert rows["total"] == before + 2
    assert sorted(c["body"] for c in rows["items"] if "한 번만" in c["body"]) == ["[TEST] 답글도 한 번만", "[TEST] 한 번만 올라가요"]


def test_deleted_post_does_not_ask_for_its_comments_again(talk):
    page, post, *_ = talk
    page.goto("http://localhost/parent/feed")
    card = page.locator(".ipost").filter(has_text="주말에 놀이터 갈 분 계세요?")
    card.get_by_role("button", name="댓글 5개").click()
    card.get_by_text("저희 토요일 오전에 가려고요!").wait_for()
    asked = []
    page.on("request", lambda r: asked.append(r.url) if f"/posts/{post}/comments" in r.url else None)
    card.get_by_role("button", name="글 메뉴").click()
    card.get_by_role("button", name="글 지우기").click()
    card.locator(".btn.danger").click()
    page.get_by_text("글을 지웠어요").wait_for()
    card.wait_for(state="detached")
    page.wait_for_timeout(500)
    assert asked == []


def test_comment_notice_opens_that_post(talk):
    page, post, *_ = talk
    page.goto("http://localhost/parent/notifications")
    page.get_by_role("button", name=re.compile("새 댓글이 달렸어요")).first.click()
    page.wait_for_url(f"**/parent/feed?post={post}")
    page.get_by_text("저희 토요일 오전에 가려고요!").wait_for()
    assert page.locator(".ipost").count() == 1


@pytest.mark.parametrize("login,role", [("teacher01", "teacher"), ("director01", "director")])
def test_staff_comment_notice_opens_that_post(tour, client, login, role, notification_daytime):
    page, _ = tour
    act_as(page, client, login)
    post = client.post(f"{BASE}/organizations/{seed.ORG}/posts", headers=sign(login),
                       files=[("body", (None, "블록 마을 놀이 모습이에요.")), ("child_ids", (None, "[]"))]).json()["post"]["id"]
    write(client, "parent-c4-01", post, "가온이가 말한 기찻길이 이거였군요.")
    page.goto(f"http://localhost/{role}/notifications")
    page.get_by_role("button", name=re.compile("새 댓글이 달렸어요")).first.click()
    page.wait_for_url(f"**/{role}/feed?post={post}")
    page.get_by_text("가온이가 말한 기찻길이 이거였군요.").wait_for()


def test_reply_notice_opens_a_neighborhood_post(tour, client):
    """이웃 원 보호자의 글은 동네 칸에서만 보여요. 거기 쓴 내 댓글에 답글이 달려도 그 글이 열려요."""
    page, _ = tour
    post = client.get(f"{BASE}/feed/neighborhood", headers=sign("parent01")).json()["items"][-1]["id"]
    mine = write(client, "parent01", post, "저희 지난주에 다녀왔어요!")
    write(client, "neighbor01", post, "예약해야 하나요?", mine)
    page.goto("http://localhost/parent/notifications")
    page.get_by_role("button", name=re.compile("새 댓글이 달렸어요")).first.click()
    page.wait_for_url(f"**/parent/feed?post={post}")
    page.get_by_text("저희 지난주에 다녀왔어요!").wait_for()
    assert page.locator(".ipost").count() == 1


@pytest.mark.parametrize("login,role", [("teacher01", "teacher"), ("director01", "director")])
def test_staff_see_that_a_post_is_open_to_the_neighborhood(tour, client, login, role):
    """동네에도 공개된 글은 다른 원 보호자가 댓글까지 봐요. 쓰기 전에 그대로 알려요."""
    page, _ = tour
    act_as(page, client, login)
    town, ours = "동네에도 공개된 글이에요. 다른 원 보호자도 댓글을 볼 수 있어요.", client.post(
        f"{BASE}/organizations/{seed.ORG}/posts", headers=sign(login), files=[("body", (None, "[TEST] 우리 원만 봐요")), ("child_ids", (None, "[]"))]).json()["post"]["id"]
    shared = next(p for p in client.get(f"{BASE}/organizations/{seed.ORG}/posts", headers=sign(login)).json()["items"] if p["share_neighborhood"])
    page.goto(f"http://localhost/{role}/feed?post={shared['id']}")
    page.get_by_text(town).wait_for()
    assert page.get_by_text("원 전체와 동네").count() == 1
    page.goto(f"http://localhost/{role}/feed?post={ours}")
    page.get_by_label("댓글 쓰기").wait_for()
    assert not page.get_by_text(town).count()
