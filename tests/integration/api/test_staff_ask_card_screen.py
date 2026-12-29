from tests.integration.api.test_mt_web_reviews import browser, web  # noqa: F401


def test_edit_refills_the_request_without_running_it(web):  # noqa: F811
    page, open_page, _, _ = web
    day = {"key": "date", "label": "날짜", "value": "2026-12-17", "text": "12월 17일 (목)"}
    cards = [{"kind": "event_add", "title": f"[TEST] 일정 {n}", "before": None, "after": [day], "note": None, "steps": []} for n in (1, 2)]
    page.route("**/api/v1/staff/ask", lambda r: r.fulfill(json={"answer": "이렇게 해 드릴까요?", "evidence": [], "conflict": False, "actions": cards}))
    open_page("teacher", "/teacher/ask")
    box = page.get_by_label("궁금한 것이나 부탁할 일")
    box.fill("[TEST] 바꿔 주세요")
    box.press("Enter")
    first, second = (page.get_by_role("region", name=card["title"]).get_by_role("button") for card in cards)
    second.last.wait_for()
    assert first.all_text_contents() == ["네", "아니요", "고치기"]
    sent = []
    page.on("request", lambda r: sent.append(r.url) if "/api/" in r.url else None)
    first.last.click()
    page.get_by_text("요청을 고치기로 했어요", exact=True).wait_for()
    page.wait_for_timeout(500)
    assert box.evaluate("el => el === document.activeElement") and box.input_value() == "[TEST] 바꿔 주세요"
    assert box.get_attribute("placeholder") == "요청을 고쳐서 보내 주세요"
    assert sent == [] and (first.count(), second.count()) == (0, 3)
