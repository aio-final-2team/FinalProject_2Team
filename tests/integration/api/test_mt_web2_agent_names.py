"""[TEST] 빌드한 화면에서 담당 이름을 확인하고 사람·본문·서버 기록은 그대로 둔다."""

from app.mock import store
from tests.integration.api.test_cards import create, detail
from tests.integration.api.test_daily_notes import batch
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


def test_card_history_keeps_server_codes_and_text(web, client, parent, teacher):
    body = "[TEST] 자료 AI라는 표현도 그대로 두세요."
    rid, cid = create(client, parent, teacher, body=body)
    data = detail(client, teacher, cid)
    codes = {row["agent_name"] for row in data["timeline"]}
    assert {"supervisor", "document", "checker"} <= codes
    events = [e.detail for e in store.state().events if str(e.request_id) == rid]
    assert events and body not in str(events)
    # 같은 화면이 받는 A 담당 코드와 모르는 코드도 확인한다.
    for code in ("photo", "note", "schedule", "reply", "memory", "code", "unknown", "constructor", None):
        data["timeline"].append({**data["timeline"][-1], "actor_type": "agent", "agent_name": code})
    data["warnings"] = ["check_unavailable"]
    data["card"]["check_result"] = {"passed": False, "issues": [{"problem": "[TEST] " + "긴" * 100}]}
    page, open_page, writes, _ = web
    page.route(f"**/cards/{cid}", lambda r: r.fulfill(json=data))
    open_page("teacher", f"/teacher/inbox/{cid}")
    card = page.get_by_role("article")
    card.locator("summary").click()
    # 최신 항목이 맨 위에 있고 앞의 이력은 접힌 목록 안에 있다.
    names = card.locator("details ol li b").all_text_contents() + [card.locator("ol li b").first.inner_text()]
    assert "슈퍼바이저 에이전트" in names and "학부모" in names
    assert "체크 에이전트" in names and names.count("답변 에이전트") == 2
    assert names[-9:] == [
        "포토 에이전트", "알림장 에이전트", "스케줄 에이전트", "답변 에이전트",
        "메모리 에이전트", "시스템", "에이전트", "에이전트", "에이전트",
    ]
    assert "체크 에이전트가 이 초안을" in card.inner_text()
    assert card.get_by_role("list", name="확인해 주세요").get_by_text("체크 에이전트", exact=True).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert body in card.inner_text() and not writes
    assert card.get_by_role("textbox", name="답변 에이전트 초안 고치기").input_value() == data["card"]["draft"]["text"]


def test_note_writers_and_checker(web):
    page, open_page, writes, _ = web
    page.route("**/daily-notes/drafts/job", lambda r: r.fulfill(json={"input_id": "job", "draft_status": "running"}))
    key = f"yuchion.input.{batch()['classroom_id']}.{batch()['note_date']}"
    page.add_init_script(f"localStorage.setItem('{key}', 'job')")
    open_page("teacher", "/teacher/notes")
    page.get_by_text("작성·검사 중", exact=True).wait_for()
    steps = page.locator("section ol b").all_text_contents()
    assert steps[:3] == ["알림장 에이전트가 써요", "메모리 에이전트가 말투를 알려 줘요", "체크 에이전트가 대조해요"]
    assert not writes


def test_note_sources_and_care_at_small_width(web):
    page, open_page, writes, _ = web
    page.set_viewport_size({"width": 320, "height": 740})
    sentence = "[TEST] 나비를 봤어요."
    child = {"key": "child", "label": "아이 이야기", "value": sentence, "source": {"type": "teacher_input"}}
    check = {"id": "one", "item_key": "child", "kind": "not_in_memo", "problem": "[TEST] 확인", "sentence": sentence}
    note = {"id": "story", "child_id": "one", "note_date": batch()["note_date"], "status": "needs_check", "content": {"items": [child]},
            "open_checks": [check]}
    care = {**note, "id": "care", "child_id": "two",
            "open_checks": [{**check, "item_key": "pickup", "kind": "request_missed", "sentence": None}]}
    page.route("**/daily-notes?*", lambda r: r.fulfill(json={"items": [note, care]}))
    open_page("teacher", "/teacher/notes")
    page.get_by_text("초안 준비 결과").wait_for()
    assert "알림장 에이전트" in page.locator("main").inner_text()
    page.locator('a[href="/teacher/notes/story"]').first.click()
    page.get_by_text("보호자에게 이렇게 보여요").wait_for()
    assert page.get_by_text("알림장 에이전트", exact=True).count() == 2
    assert page.get_by_text("체크 에이전트", exact=True).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    open_page("teacher", "/teacher/notes/care")
    page.get_by_text("선생님 확인", exact=True).wait_for()
    assert "체크 에이전트" not in page.locator("main").inner_text() and not writes


def test_staff_ask_label_and_unmodified_answer(web):
    page, open_page, _, _ = web
    answer = "[TEST] 자료 AI라는 표현을 검색했어요."
    page.route("**/staff/ask", lambda r: r.fulfill(json={
        "answer": answer, "evidence": [{"document_id": "one", "title": "[TEST] 자료"}]}))
    open_page("teacher", "/teacher/ask")
    page.get_by_role("textbox", name="질문").fill("[TEST] 용어")
    page.get_by_role("button", name="묻기", exact=True).click()
    page.get_by_text(answer, exact=True).wait_for()
    assert page.get_by_text("답변 에이전트", exact=True).is_visible()
    assert page.get_by_role("link", name="질문하기").get_attribute("href") == "/teacher/ask"
    page.set_viewport_size({"width": 1280, "height": 800})
    assert page.get_by_role("link", name="답변 에이전트에게 묻기").get_attribute("href") == "/teacher/ask"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_teacher_photo_and_memory_labels(web):
    page, open_page, writes, _ = web
    open_page("teacher", "/teacher/photos")
    page.get_by_text("오늘 사진 올리기", exact=False).first.wait_for()
    assert "포토 에이전트" in page.locator("main").inner_text()
    page.get_by_role("button", name="내 정보", exact=True).click()
    page.get_by_role("button", name="에이전트가 기억한 내용").click()
    page.get_by_role("heading", name="에이전트가 기억한 내용").wait_for()
    assert "메모리 에이전트" in page.locator("main").inner_text() and not writes


def test_legacy_automatic_message_does_not_claim_a_teacher_or_a_writer(web):
    page, open_page, writes, _ = web
    body = "[TEST] 정해진 안내 글"
    page.route("**/api/v1/requests/history", lambda r: r.fulfill(json={
        "request": {"id": "history", "type": "inquiry", "status": "sent_or_booked", "title": "[TEST] 지난 문의",
                    "status_label": "바로 안내함", "created_at": "2026-12-01T01:00:00Z"},
        "messages": [{"id": 1, "sender_type": "agent", "body": body, "created_at": "2026-12-01T01:00:00Z"}]}))
    open_page("parent", "/parent/requests/history")
    page.get_by_text(body, exact=False).first.wait_for()
    assert page.get_by_text("유치온 자동 안내", exact=True).is_visible()
    assert page.get_by_text("정해진 문구", exact=True).is_visible() and not writes


def test_staff_ask_checker_notice_only_at_end_of_answer(web):
    from app.core.staff_ask import UNCHECKED_NOTE

    page, open_page, _, _ = web
    quote = "[TEST] 검사 AI라는 표현이 들어간 원문"
    answer = f"{quote}\n\n{UNCHECKED_NOTE}"
    page.route("**/staff/ask", lambda r: r.fulfill(json={
        "answer": answer, "evidence": [{"document_id": "one", "title": "[TEST] 자료"}]}))
    open_page("teacher", "/teacher/ask")
    page.get_by_role("textbox", name="질문").fill("[TEST] 자료")
    page.get_by_role("button", name="묻기", exact=True).click()
    page.get_by_text(quote, exact=True).wait_for()
    assert page.get_by_text(UNCHECKED_NOTE.replace("검사 AI", "체크 에이전트"), exact=True).is_visible()
    assert page.evaluate("v => Object.values(sessionStorage).some(s => s.includes(v))", UNCHECKED_NOTE)
