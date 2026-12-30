"""[TEST] 활동 제안부터 보호자 열람까지 빌드한 웹과 알림장 API로 확인한다."""

from urllib.parse import urlsplit
from uuid import UUID

import pytest

from app import backend
from app.core import note_activities as rules
from app.mock import seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_daily_notes import batch, confirm_all, note_backend as note_backend
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_note_activities import (
    file_photo, inputs, model_answer, note_photo_env as note_photo_env, suggest_env as suggest_env, suggestion_events,
)
from tests.integration.api.test_note_v05 import events
from tests.integration.api.test_resources import note_list

MEMO = "[TEST] 빨간 블록으로 놀았어요."
HINT = "[TEST] 사진에는 노란 블록이 보여요. 블록 색을 확인해 주세요."
LONG_HINT = "[TEST] " + "가" * 193
EDIT = "[TEST] 노란 블록으로 탑을 쌓았어요."
KEEP = "[TEST] 그림책을 읽었어요."
DROP = "[TEST] 공놀이를 했어요."
LABEL = "확인이 필요해요"


@pytest.fixture
def notebook(web, client, note_photo_env):
    page, open_page, writes, _ = web
    page.set_default_timeout(15000)
    photo_id = file_photo(note_photo_env)
    if note_photo_env == "mock":
        store.state().class_photos[UUID(photo_id)]["blur_score"] = None
    # 아이가 없는 사진은 교사가 확인해야 활동 찾기에 쓸 수 있다.
    backend.class_photos.confirm_no_children(backend.users.get_user(seed.TEACHER), UUID(photo_id), True)

    def api(route):
        req = route.request
        url = urlsplit(req.url)
        if req.method != "GET":
            writes.append((req.method, url.path, req.post_data_json))
        res = client.request(req.method, url.path, params=url.query, content=req.post_data,
                             headers={"Authorization": req.headers["authorization"], "Content-Type": "application/json"})
        route.fulfill(status=res.status_code, body=res.content, content_type=res.headers["content-type"])

    # 공통 틀은 검토함 시험의 빈 응답을 쓰고, 사진과 알림장만 실제 HTTP 경로에 연결한다.
    for path in ("classrooms/*/class-photos?*", "classrooms/*/children", "classrooms/*/note-activities/suggest",
                 "class-photos/*/file", "daily-notes**", "me"):
        page.route(f"http://localhost{BASE}/{path}", api)
    return page, open_page, writes, photo_id


def assert_private(value):
    for marker in ("check_note", HINT, LONG_HINT, rules.CHECK_NOTE, LABEL):
        assert marker not in str(value)


def test_checks_stay_with_teacher(notebook, client, teacher, parent, note_photo_env, monkeypatch):
    page, open_page, writes, key = notebook
    rows = model_answer([key])["activities"]
    rows[0].update(title="블록 놀이", text=MEMO, check_note=HINT)
    rows[1].update(title="책 읽기", text=KEEP)
    rows[2].update(title="공놀이", text=DROP, check_note=LONG_HINT)
    rows.append({**rows[0], "title": "선생님 기록", "sources": ["teacher_text"], "confirmed": True})
    # 사진으로 찾을 때 화면은 선생님 글을 보내지 않는다. 확인된 후보도 섞이게 글이 있는 요청으로 답한다.
    monkeypatch.setattr(rules, "mock_suggest", lambda payload: payload.update(teacher_text=MEMO) or {"activities": rows})
    open_page("teacher", "/teacher/notes?step=activity")
    cards = page.locator("section.card.act")
    cards.first.wait_for()
    event, = suggestion_events(note_photo_env)
    assert event["activity_count"] == 4 and event["photo_count"] == 1
    assert MEMO not in str(event) and KEEP not in str(event) and DROP not in str(event)
    assert_private(event)
    from playwright.sync_api import expect
    expect(cards.first).to_contain_text(HINT)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    # 현재 활동 카드는 처음 한 건을 고른다. 둘째를 더 고르고 첫째 문장을 고친다.
    cards.nth(1).locator("label").first.click()
    expect(cards.nth(1).get_by_role("checkbox", name="책 읽기", exact=True)).to_be_checked()
    first = cards.first
    first.get_by_role("button", name="문장 고치기").click()
    editor = first.get_by_role("textbox", name="블록 놀이 문장", exact=True)
    assert editor.input_value() == MEMO
    editor.fill(EDIT)
    first.get_by_role("button", name="다 고쳤어요").click()
    page.get_by_role("button", name="알림장 자료", exact=True).click()
    page.get_by_role("button", name="활동 찾기", exact=True).click()
    cards.first.get_by_text(EDIT, exact=True).wait_for()
    page.get_by_role("button", name="활동 2개로 초안 만들기", exact=True).click()
    page.wait_for_url("**/teacher/notes/check")
    send = page.get_by_role("button", name="20명에게 보내기", exact=True)
    send.wait_for()
    assert send.is_disabled()
    assert [path for _, path, _ in writes] == [
        f"{BASE}/classrooms/{batch()['classroom_id']}/note-activities/suggest", BASE + "/daily-notes/drafts"]
    assert_private(writes)
    items = writes[-1][2]["activity_items"]
    assert [row["text"] for row in items] == [EDIT, KEEP]
    assert all(row["confirmed"] for row in items)
    assert [row["sources"] for row in items] == [rows[i]["sources"] for i in (0, 1)]
    saved_input, = inputs(note_photo_env)
    assert saved_input["activities"] == EDIT + "\n" + KEEP
    assert_private(saved_input)

    drafts = note_list(client, teacher).json()["items"]
    assert len(drafts) == 20
    assert_private(drafts)
    assert_private(page.locator("body").inner_text())
    confirm_all(client, teacher, drafts)
    page.goto("http://localhost/teacher/notes/check")
    preview = page.get_by_role("region", name="보내기 전 미리보기")
    preview.get_by_text(EDIT, exact=False).first.wait_for()
    assert KEEP in preview.inner_text()
    assert_private(preview.inner_text())
    send.click()
    dialog = page.get_by_role("dialog", name="알림장 보내기 확인")
    assert_private(dialog.inner_text())
    params = {"date": batch()["note_date"]}
    assert not client.get(BASE + "/daily-notes", headers=parent, params=params).json()["items"]
    with page.expect_response("**/api/v1/daily-notes/send") as sent:
        dialog.get_by_role("button", name="20명에게 보내기", exact=True).click(delay=500)
    assert sent.value.status == 200 and sent.value.json()["sent_count"] == 20
    page.wait_for_url("**/teacher/notes/history?date=*")
    note, = client.get(BASE + "/daily-notes", headers=parent, params=params).json()["items"]
    assert note["status"] == "sent"
    assert next(line["value"] for line in note["content"]["items"] if line["key"] == "day") == EDIT + "\n" + KEEP
    assert_private(note)
    history = events(note_photo_env, note["id"])
    assert history[-1]["action"] == "daily_note_sent"
    assert all(s not in str(history) for s in (MEMO, EDIT, KEEP, DROP))
    assert_private(history)
    open_page("parent", f"/parent/notes/{batch()['note_date']}")
    article = page.get_by_role("article").filter(has_text=EDIT)
    article.wait_for()
    assert KEEP in article.inner_text()
    assert_private(article.inner_text())


def test_confirmed_candidates_need_no_notice(notebook, note_photo_env, monkeypatch):
    page, open_page, _, key = notebook
    page.set_viewport_size({"width": 1280, "height": 800})
    answer = model_answer([key], sources=["teacher_text"], confirmed=True, text=MEMO)
    monkeypatch.setattr(rules, "mock_suggest", lambda payload: payload.update(teacher_text=MEMO) or answer)
    open_page("teacher", "/teacher/notes?step=activity")
    page.locator("section.card.act").first.wait_for()
    assert_private(page.locator("body").inner_text())
    event, = suggestion_events(note_photo_env)
    assert event["activity_count"] == 3 and MEMO not in str(event)
