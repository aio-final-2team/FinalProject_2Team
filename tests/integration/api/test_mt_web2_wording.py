"""[TEST] 교사·보호자 문구와 390px 화면을 실제 headless Chromium에서 확인한다."""

import json
import os
from pathlib import Path

import pytest

from app.core.staff_ask import UNCHECKED_NOTE
from app.mock import store
from tests.integration.api.test_cards import create, detail
from tests.integration.api.test_daily_notes import batch
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.fixture(autouse=True)
def page_timeout(web):
    web[0].set_default_timeout(15000)


def shot(page, tmp_path, name):
    folder = Path(os.environ.get("WEB2_SHOTS", str(tmp_path)))
    folder.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(folder / f"{name}-390.png"), full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_drafting_names_fit_390(web, tmp_path):
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": 390, "height": 844})
    page.route("**/daily-notes/drafts/job", lambda r: r.fulfill(json={"input_id": "job", "draft_status": "running"}))
    key = f"yuchion.input.{batch()['classroom_id']}.{batch()['note_date']}"
    page.add_init_script(f"localStorage.setItem('{key}', 'job')")
    open_page("teacher", "/teacher/notes")
    page.get_by_text("작성·검사 중", exact=True).wait_for()
    assert page.locator("section ol b").all_text_contents()[:3] == [
        "알림장 에이전트가 써요", "메모리 에이전트가 말투를 알려 줘요", "체크 에이전트가 대조해요",
    ]
    assert page.locator("section ol li").evaluate_all("""rows => rows.every(row => {
        const [icon, text] = [...row.children].slice(-2);
        return icon.getBoundingClientRect().right <= text.getBoundingClientRect().left;
    })""")
    shot(page, tmp_path, "x3-drafting")
    assert not writes


def test_completed_check_uses_confirmation(web, tmp_path):
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": 390, "height": 844})
    page.route("**/daily-notes?*", lambda r: r.fulfill(json={"items": [{
        "id": "story", "child_id": "one", "note_date": batch()["note_date"], "status": "draft",
        "content": {"items": []}, "open_checks": [],
    }]}))
    open_page("teacher", "/teacher/notes")
    page.get_by_text("초안 준비 결과", exact=True).wait_for()
    assert "체크 에이전트가 확인을 마쳤어요." in page.locator("main").inner_text()
    shot(page, tmp_path, "x3-checked")
    assert not writes


@pytest.mark.parametrize("role", ["parent", "teacher", "director"])
def test_memory_names_and_delete_preview(web, role, tmp_path):
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": 390, "height": 844})
    body = "[TEST] 기억 본문은 그대로예요"
    page.route("**/memories?*", lambda r: r.fulfill(json={"items": [{
        "id": 1, "kind": "preference", "content": body, "structured": {}, "reason_code": None,
        "created_at": "2026-12-17T01:00:00Z", "source": "memory",
    }], "total": 1}))
    open_page(role, f"/{role}/memory")
    page.get_by_text(body, exact=True).wait_for()
    assert page.get_by_role("heading", name="유치온이 기억한 내용", exact=True).is_visible()
    if role == "parent":
        assert "유치온은 확인하신 내용만 참고해요." in page.locator("main").inner_text()
    else:
        assert "메모리 에이전트가 내 결정에서 배운 내용이에요." in page.locator("main").inner_text()
    page.get_by_role("button", name="이 기억 지우기", exact=True).click()
    assert page.get_by_text("지우면 유치온이 더 이상 이 내용을 참고하지 않아요.", exact=True).is_visible()
    shot(page, tmp_path, f"x3-memory-{role}")
    assert not writes


def test_memory_menu_and_question_navigation(web, tmp_path):
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": 390, "height": 844})
    open_page("teacher", "/teacher/ask")
    assert page.get_by_role("heading", name="AI에게 묻기", exact=True).is_visible()
    mobile = page.get_by_role("link", name="AI에게 묻기", exact=True)
    assert mobile.is_visible() and mobile.get_attribute("href") == "/teacher/ask"
    shot(page, tmp_path, "x3-question")
    page.get_by_role("button", name="내 정보", exact=True).click()
    page.get_by_role("button", name="유치온이 기억한 내용", exact=True).click()
    page.get_by_role("heading", name="유치온이 기억한 내용", exact=True).wait_for()
    page.set_viewport_size({"width": 1280, "height": 800})
    desktop = page.get_by_role("link", name="AI에게 묻기", exact=True)
    assert desktop.is_visible() and desktop.get_attribute("href") == "/teacher/ask"
    assert not writes


@pytest.mark.parametrize("notice", [UNCHECKED_NOTE, UNCHECKED_NOTE + " \n\t", UNCHECKED_NOTE.replace(".", ""), UNCHECKED_NOTE + ".\n"],
                         ids=["original", "trailing-space", "without-period", "extra-period"])
def test_checker_suffix_preserves_body_and_saved_answer(web, notice):
    page, open_page, writes, _ = web
    quote = "[TEST] 검사 AI라는 원문과 마침표.는 그대로예요."
    answer = quote + "\n\n" + notice
    questions = []

    def respond(route):
        questions.append(route.request.post_data_json)
        route.fulfill(json={"answer": answer, "evidence": [{"document_id": "one", "title": "[TEST] 자료"}]})

    page.route("**/staff/ask", respond)
    open_page("teacher", "/teacher/ask")
    page.get_by_role("textbox", name="질문", exact=True).fill("[TEST] 자료")
    page.get_by_role("button", name="묻기", exact=True).click()
    page.get_by_text(quote, exact=True).wait_for()
    assert page.get_by_text(notice.replace("검사 AI", "체크 에이전트").strip(), exact=True).is_visible()
    saved = page.evaluate("Object.entries(sessionStorage).find(([k]) => k.startsWith('yuchion.ask.'))[1]")
    assert json.loads(saved)[0]["a"]["answer"] == answer
    assert questions == [{"question": "[TEST] 자료"}] and not writes


def test_quoted_checker_notice_inside_answer_stays_unchanged(web):
    page, open_page, _, _ = web
    answer = "[TEST] 인용\n\n" + UNCHECKED_NOTE + "\n\n[TEST] 이어지는 원문이에요."
    page.route("**/staff/ask", lambda r: r.fulfill(json={
        "answer": answer, "evidence": [{"document_id": "one", "title": "[TEST] 자료"}]}))
    open_page("teacher", "/teacher/ask")
    page.get_by_role("textbox", name="질문", exact=True).fill("[TEST] 인용")
    page.get_by_role("button", name="묻기", exact=True).click()
    page.get_by_text(UNCHECKED_NOTE, exact=True).wait_for()
    assert "체크 에이전트" not in page.locator("main").inner_text()


def test_parent_automatic_notice_and_album(web, tmp_path):
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": 390, "height": 844})
    body = "[TEST] 정해진 안내 원문"
    page.route("**/api/v1/requests/history", lambda r: r.fulfill(json={
        "request": {"id": "history", "type": "inquiry", "status": "sent_or_booked", "title": "[TEST] 지난 문의",
                    "status_label": "바로 안내함", "created_at": "2026-12-01T01:00:00Z"},
        "messages": [{"id": 1, "sender_type": "agent", "body": body, "created_at": "2026-12-01T01:00:00Z"}]}))
    open_page("parent", "/parent/requests/history")
    page.get_by_text(body, exact=False).first.wait_for()
    assert page.get_by_text("자동 안내", exact=True).is_visible()
    assert page.get_by_text("유치온 자동 안내", exact=True).is_visible()
    shot(page, tmp_path, "x3-auto-notice")
    page.route("**/api/v1/me", lambda r: r.fulfill(json={"children": [{
        "id": "one", "display_name": "[TEST] 아이", "classroom_id": "room",
    }]}))
    open_page("parent", "/parent/feed?tab=mine")
    region = page.get_by_role("region", name="사진 속 아이 확인", exact=True)
    region.wait_for()
    assert "포토 에이전트가 준비되면" in region.inner_text()
    assert region.get_by_role("button", name="맞아요", exact=True).is_disabled()
    page.get_by_role("button", name="공유", exact=True).click()
    page.get_by_text("포토 에이전트가 준비되면 열려요", exact=True).wait_for()
    shot(page, tmp_path, "x3-album")
    assert not writes


@pytest.mark.parametrize(("kind", "request_type", "agent"), [
    ("reply_draft", "inquiry", "답변 에이전트"),
    # 실제 서버는 스케줄 담당의 상담 추가 질문(needs_info)을 공개 카드에서 reply_draft로 바꾼다.
    ("reply_draft", "consultation", "스케줄 에이전트"),
    ("consult_slots", "consultation", "스케줄 에이전트"),
    ("needs_info", "consultation", "스케줄 에이전트"),
    ("daily_note", "inquiry", "알림장 에이전트"),
    ("director_report", "inquiry", None),
], ids=["reply", "consultation-question", "consultation-slots", "consultation-needs-info", "note", "report"])
def test_card_draft_kind_and_single_writer(web, client, parent, teacher, kind, request_type, agent, tmp_path):
    body = "[TEST] 문의 본문"
    rid, cid = create(client, parent, teacher, body=body)
    data = detail(client, teacher, cid)
    before = detail(client, teacher, cid)
    events = [e.detail for e in store.state().events if str(e.request_id) == rid]
    assert body not in str(events)
    data["card"]["kind"] = kind
    data["request"]["type"] = request_type
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": 390, "height": 844})
    page.route(f"**/cards/{cid}", lambda r: r.fulfill(json=data))
    open_page("teacher", f"/teacher/inbox/{cid}")
    heading = page.get_by_role("heading", name="초안, 고칠 수 있어요", exact=True)
    heading.wait_for()
    section = heading.locator("..")
    assert section.get_by_text(f"{agent} 초안" if agent else "초안", exact=True).count() == 1
    label = f"{agent} 초안 고치기" if agent else "초안 고치기"
    assert section.get_by_role("textbox", name=label, exact=True).input_value() == before["card"]["draft"]["text"]
    shot(page, tmp_path, f"x3-card-{kind}-{request_type}")
    assert not writes and detail(client, teacher, cid) == before
