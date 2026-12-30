"""[TEST] 투약·하원을 보낸 뒤 이어 쓴 마지막 글이 칸과 어긋나면 담임·원장 화면에서 칸보다 먼저 보이는지 봐요."""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from app.mock import seed
from tests.integration.api.helpers import create
from tests.integration.api.test_m732_screens import browser as browser, live as live, private, web as web

BUS = "[TEST] 근무가 바뀌어서 오늘 아빠가 못 갑니다. 5시 반 하원은 취소하고 버스 태워 주세요. 이게 최종입니다."
FIRST = "[TEST] 오늘 아빠가 데리러 갈게요."
SAID = "보호자가 마지막에 보낸 글"
NOW = datetime.now(timezone.utc).replace(microsecond=0)
AT = [(NOW - timedelta(minutes=m)).isoformat() for m in (30, 20, 10)]


def shot(page, name):
    folder = Path("var/test-artifacts/last-word")
    folder.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(folder / f"{name}_{page.viewport_size['width']}.png"))


def item(**changes):
    return dict(dict(id=str(uuid4()), type="pickup", title=FIRST, status="received", status_label="접수", created_at=AT[0], updated_at=AT[2],
                     next_action="confirm", version=3, unregistered_pickup=False, child_id=str(seed.CHILD), child_name="하늘", completed_at=None,
                     pickup_name="하늘 보호자", pickup_relation="아빠", pickup_time="17:30", missing_fields=[], changed_fields=["pickup_time"],
                     field_edits=[dict(at=AT[1], fields=["pickup_time"])],
                     last_word=dict(message_id=2, body=BUS, sent_at=AT[2], differs=True, edited_after=[])), **changes)


def care_page(page, *items):
    page.route(re.compile(r"/api/v1/care-requests\?"), lambda r: r.fulfill(json=dict(items=list(items), total=len(items))))
    said = [dict(id=n, sender_type="user", sender_role="parent", body=body, created_at=at) for n, body, at in ((1, FIRST, AT[0]), (2, BUS, AT[2]))]
    page.route(re.compile(r"/api/v1/requests/[^/]+$"), lambda r: r.fulfill(json=dict(
        request=items[0], messages=said, linked=[], care=dict(pickup_name="하늘 보호자", pickup_relation="아빠", pickup_time="17:30"))))


def before(page, first, second):
    top = [page.get_by_text(text, exact=False).first.bounding_box()["y"] for text in (first, second)]
    assert top[0] < top[1], (first, second)


def test_teacher_reads_the_last_word_before_the_fields(live):
    page, open_page, _ = live
    care_page(page, item())
    open_page("teacher", "/teacher/care")
    row = page.get_by_role("button", name=re.compile("버스 태워 주세요"))
    row.wait_for()
    shot(page, "담임_목록")
    assert SAID in row.inner_text() and "그 전에 고른 내용: 하늘 보호자" in row.inner_text().replace("\n", " ")
    row.click()
    sheet = page.get_by_role("dialog", name="하늘 하원")
    sheet.get_by_text(FIRST, exact=True).wait_for()
    shot(page, "담임_상세")
    last = sheet.get_by_role("region", name=SAID)
    assert BUS in last.inner_text()
    text = sheet.inner_text()
    # 마지막 글 → 그 전에 고른 칸 → 앞서 보낸 글 → 칸을 고친 때. 칸을 고친 일이 마지막 글보다 뒤인 것처럼 말하지 않아요
    assert text.index(BUS) < text.index("그 전에 고른 내용") < text.index("17:30") < text.index(FIRST) < text.index("보호자가 시간 칸을 고쳤어요")
    assert text.count(BUS) == 1 and "이 글을 보낸 뒤" not in text and "이 글을 쓴 뒤" not in text
    private(page)


def test_fields_changed_after_the_text_are_told_and_a_matching_text_steps_back(live):
    page, open_page, _ = live
    after = item(pickup_name="한유진", pickup_relation="엄마", last_word=dict(message_id=2, body=BUS, sent_at=AT[1], differs=None, edited_after=["pickup_name", "pickup_relation"]),
                 field_edits=[dict(at=AT[2], fields=["pickup_name", "pickup_relation"])])
    care_page(page, after)
    open_page("teacher", "/teacher/care")
    row = page.get_by_role("button", name=re.compile("버스 태워 주세요"))
    row.wait_for()
    assert "지금 칸에 적힌 내용: 한유진" in row.inner_text().replace("\n", " ")
    row.click()
    sheet = page.get_by_role("dialog", name="하늘 하원")
    sheet.get_by_text("이 글을 쓴 뒤에 오는 분, 관계 칸을 고쳤어요.", exact=True).wait_for()
    assert "그 전에 고른 내용" not in sheet.inner_text()
    care_page(page, item(last_word=dict(after["last_word"], differs=False)))
    page.reload()
    page.get_by_role("button", name=re.compile("하늘 보호자")).first.wait_for()
    assert not page.get_by_text(SAID).count()
    private(page)


def test_director_reads_the_last_word_before_the_fields(live):
    page, open_page, _ = live
    care_page(page, item())
    open_page("director", "/director/care")
    page.get_by_text("버스 태워 주세요", exact=False).first.wait_for()
    shot(page, "원장_목록")
    before(page, "버스 태워 주세요", "그 전에 고른 내용: 하늘 보호자 · 아빠 · 17:30")
    page.get_by_role("button", name=re.compile("확인")).last.click()
    sheet = page.get_by_role("dialog")
    sheet.get_by_text("아래는 그 전에 고른 내용이에요.", exact=True).wait_for()
    page.wait_for_timeout(500)  # 창이 다 올라온 뒤에 찍어요
    shot(page, "원장_확인")
    assert sheet.inner_text().index(BUS) < sheet.inner_text().index("아래는 그 전에")
    private(page)


def test_parent_sees_the_day_carried_into_the_new_request(live, client, parent):
    """한 글을 나눠 새로 만든 요청에는 "그날"이 언제인지 괄호로 붙어요. 보호자 화면에서 넘치지 않고 그대로 보여요."""
    page, open_page, _ = live
    body = "[TEST] 상담도 하고 싶어요. 아 맞다 그날(1월 4일 개학날) 점심은 뭐예요?"
    made, _ = create(client, parent, "inquiry", body)
    open_page("parent", f"/parent/requests/{made}")
    page.get_by_text(body, exact=True).first.wait_for()
    shot(page, "보호자_나눈_요청")
    private(page)
