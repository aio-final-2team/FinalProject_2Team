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
    data["card"]["check_result"] = {"passed": False, "issues": [{"problem": "[TEST] " + "긴 확인 사유 " * 15 + "끝"}]}
    page, open_page, writes, _ = web
    page.route(f"**/cards/{cid}", lambda r: r.fulfill(json=data))
    open_page("director", f"/director/inbox/{cid}")
    card = page.get_by_role("article")
    card.locator("summary").click()
    # 접힌 처리 기록을 펼치면 오래된 일부터 보인다.
    names = card.locator("details ol li b").all_text_contents()
    assert "슈퍼바이저 에이전트" in names and "학부모" in names
    assert "체크 에이전트" in names and names.count("답변 에이전트") == 2
    assert names[-9:] == [
        "포토 에이전트", "알림장 에이전트", "스케줄 에이전트", "답변 에이전트",
        "메모리 에이전트", "시스템", "에이전트", "에이전트", "에이전트",
    ]
    assert card.get_by_text("검사 확인 필요", exact=True).is_visible()
    assert card.get_by_role("list").get_by_text(data["card"]["check_result"]["issues"][0]["problem"], exact=False).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert body in card.inner_text() and not writes
    assert card.get_by_text(data["card"]["draft"]["text"], exact=True).first.is_visible()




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
    page.route("**/daily-notes?*", lambda r: r.fulfill(json={"items": [note, care], "total": 2, "page": 1, "size": 100}))
    open_page("teacher", "/teacher/notes/check")
    page.get_by_text("먼저 확인할 아이").wait_for()
    reasons = page.get_by_role("region", name="아이별 확인 사유").get_by_role("button")
    assert "초안 검사" in reasons.first.inner_text()
    assert "하원 요청" in reasons.last.inner_text() and "초안 검사" not in reasons.last.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not writes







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
    assert page.get_by_text("자동 안내", exact=True).is_visible() and not writes
