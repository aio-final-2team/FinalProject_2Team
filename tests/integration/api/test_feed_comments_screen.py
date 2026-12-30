"""[TEST] 댓글 화면: 답글은 그 댓글 밑에, 하트는 바로, 알림은 그 글로."""
import re

import pytest

from app import backend
from app.core.auth import issue_token
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_mt_web_reviews import browser as browser
from tests.integration.api.test_parent_tour import tour as tour

CLASS = f"{BASE}/classrooms/{seed.CLASS_STAR}"


def sign(login):
    uid = next(u["id"] for u in seed.USERS if u["login_id"] == login)
    return {"Authorization": "Bearer " + issue_token(backend.users.get_user(uid))}


def write(client, login, post, body, to=None):
    response = client.post(f"{BASE}/posts/{post}/comments", headers=sign(login),
                           json={"body": body, **({"reply_to": to} if to else {})})
    assert response.status_code == 201, response.text
    return response.json()["comment"]["id"]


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


def test_comment_notice_opens_that_post(talk):
    page, post, *_ = talk
    page.goto("http://localhost/parent/notifications")
    page.get_by_role("button", name=re.compile("새 댓글이 달렸어요")).first.click()
    page.wait_for_url(f"**/parent/feed?post={post}")
    page.get_by_text("저희 토요일 오전에 가려고요!").wait_for()
    assert page.locator(".ipost").count() == 1
