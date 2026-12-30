"""[TEST] 선생님 하루 화면(알림장 만들기·확인)을 빌드한 웹으로 누르는 시험. 모의 서버."""

import json
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

from tests.integration.api.card_list_fixture import card_list

from app import backend
from app.mock import notes as mock_notes, seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_daily_notes import batch
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.fixture
def day(web, client, teacher, monkeypatch):
    monkeypatch.setattr(backend, "users", store)
    monkeypatch.setattr(backend, "notes", mock_notes)
    page, open_page, writes, _ = web
    page.set_default_timeout(15000)

    def forward(route):
        req = route.request
        path = urlsplit(req.url).path
        if path.endswith("/stream") or path.endswith("/telemetry/screens"):
            return route.fulfill(status=204)
        res = client.request(req.method, path, params=urlsplit(req.url).query, content=req.post_data,
                             headers={"Authorization": req.headers.get("authorization", ""), "Content-Type": "application/json"})
        if req.method != "GET":
            writes.append((req.method, path, req.post_data_json if req.post_data else None))
        body = res.content if res.status_code != 204 else b""
        return route.fulfill(status=res.status_code, body=body, content_type=res.headers.get("content-type", "application/json"))

    page.route("http://localhost/api/**", forward)
    return page, open_page, writes


def test_long_child_records_are_not_cut_by_the_screen(day, client, teacher):
    """AUDIT 3번: 아이 기록을 500자에서 자르지 않는다. 화면은 아이 메모를 보내지 않고 서버가 기록 전체를 읽는다."""
    page, open_page, writes = day
    for part in ("[TEST] " + "가" * 300, "[TEST] " + "나" * 300, "[TEST] 맨 끝 알레르기 기록"):
        res = client.post(f"{BASE}/classrooms/{seed.CLASS_STAR}/records", headers=teacher,
                          json={"child_id": str(seed.CHILD), "body": part})
        assert res.status_code == 201, res.text
    open_page("teacher", "/teacher/notes?step=activity")
    # 오늘 사진이 없으면 활동 후보를 못 만드니 직접 쓰는 칸이 바로 열린다
    page.get_by_role("textbox", name="오늘 반 활동", exact=True).fill("[TEST] 산책")
    page.get_by_role("button", name="직접 쓴 활동으로 초안 만들기").click()
    page.wait_for_url("**/teacher/notes/check")
    drafts = [w for w in writes if w[0] == "POST" and w[1] == f"{BASE}/daily-notes/drafts"]
    assert len(drafts) == 1 and drafts[0][2]["child_memos"] == []
    notes = client.get(f"{BASE}/daily-notes", headers=teacher,
                       params={"date": batch()["note_date"], "classroom_id": str(seed.CLASS_STAR)}).json()["items"]
    child, = [n for n in notes if n["child_id"] == str(seed.CHILD)]
    assert "맨 끝 알레르기 기록" in next(i["value"] for i in child["content"]["items"] if i["key"] == "child")


@pytest.mark.parametrize("width", [390, 1280])
def test_child_without_draft_gets_a_box_to_write(day, client, teacher, width):
    """AUDIT 8번: 초안을 못 만든 아이는 확인 화면에서 직접 쓰고 저장할 수 있고, 그 글은 오늘 기록에도 남는다."""
    from playwright.sync_api import expect

    page, open_page, writes = day
    page.set_viewport_size({"width": width, "height": 844})
    created = client.post(f"{BASE}/daily-notes/drafts", headers=teacher, json={
        **batch(), "activities": "[TEST] 산책", "supplies": "", "child_memos": []})
    assert created.status_code == 202
    note, = [n for n in store.state().notes.values() if n.child_id == seed.CHILD]
    note.content["items"] = [i for i in note.content["items"] if i["key"] != "child"]
    note.status = "needs_check"
    note.open_checks = [{"id": str(uuid4()), "item_key": "child", "kind": "draft_failed",
                         "problem": "이 아이 초안을 만들지 못했어요.", "action": "다시 만들거나 직접 써 주세요.",
                         "sentence": None, "request_id": None}]
    open_page("teacher", "/teacher/notes/check")
    page.get_by_text("이 아이 초안을 만들지 못했어요.").first.click()
    page.get_by_role("textbox", name="아이 메모 쓰기").fill("[TEST] 오늘 블록을 높이 쌓았어요.")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="고친 대로 저장").click()
    expect(page.get_by_text("이 아이 초안을 만들지 못했어요.")).to_have_count(0)
    patch, = [w for w in writes if w[0] == "PATCH" and w[1] == f"{BASE}/daily-notes/{note.id}"]
    lines = patch[2]["content"]["items"]
    assert [l["key"] for l in lines].count("child") == 1
    child = next(l for l in lines if l["key"] == "child")
    assert child["value"] == "[TEST] 오늘 블록을 높이 쌓았어요." and child["source"] == {"type": "teacher_input"}
    assert patch[2]["confirm"] is True
    posts = [w for w in writes if w[0] == "POST" and w[1].endswith("/records")]
    assert posts and posts[0][2]["body"] == "[TEST] 오늘 블록을 높이 쌓았어요." and posts[0][2]["child_id"] == str(seed.CHILD)


def test_record_that_fails_to_save_is_told_and_can_be_retried(day, client, teacher):
    """알림장에는 들어갔지만 오늘 기록 저장이 실패하면 말없이 넘기지 않고 알린 뒤 다시 남길 수 있다."""
    page, open_page, writes = day
    client.post(f"{BASE}/daily-notes/drafts", headers=teacher, json={**batch(), "activities": "[TEST] 산책", "supplies": "", "child_memos": []})
    note, = [n for n in store.state().notes.values() if n.child_id == seed.CHILD]
    note.content["items"] = [i for i in note.content["items"] if i["key"] != "child"]
    note.status = "needs_check"
    note.open_checks = [{"id": str(uuid4()), "item_key": "child", "kind": "draft_failed", "problem": "이 아이 초안을 만들지 못했어요.",
                         "action": None, "sentence": None, "request_id": None}]
    failures = []

    def flaky(route):
        if route.request.method == "POST" and not failures:
            failures.append(1)
            return route.fulfill(status=500, json={"error": {"code": "INTERNAL", "message": "x"}})
        return route.fallback()

    page.route("http://localhost/api/v1/classrooms/*/records", flaky)
    open_page("teacher", "/teacher/notes/check")
    page.get_by_text("이 아이 초안을 만들지 못했어요.").first.click()
    page.get_by_role("textbox", name="아이 메모 쓰기").fill("[TEST] 오늘 블록을 높이 쌓았어요.")
    page.get_by_role("button", name="고친 대로 저장").click()
    page.get_by_text("오늘 기록에는 못 남겼어요").wait_for()
    assert [w for w in writes if w[0] == "PATCH" and w[1] == f"{BASE}/daily-notes/{note.id}"]
    page.get_by_role("button", name="다시 남기기").click()
    page.get_by_text("오늘 기록에는 못 남겼어요").wait_for(state="detached")
    records = client.get(f"{BASE}/classrooms/{seed.CLASS_STAR}/records", headers=teacher,
                         params={"date": batch()["note_date"]}).json()["items"]
    assert [r["body"] for r in records] == ["[TEST] 오늘 블록을 높이 쌓았어요."]


def test_consultation_cancelled_notification_opens_that_consultation(day, client):
    """상담 취소 알림은 받은함이 아니라 그 상담 화면으로 간다."""
    page, open_page, writes = day
    request_id = str(uuid4())

    def listing(route):
        if route.request.method != "GET":
            return route.fallback()
        return route.fulfill(json={"total": 1, "items": [{
            "id": 1, "kind": "consultation_cancelled", "title": "상담이 취소됐어요", "body": "[TEST] 보호자가 취소했어요",
            "request_id": request_id, "subject_type": "card", "subject_id": str(uuid4()), "read_at": None,
            "deliver_after": "2026-12-24T09:00:00+09:00"}]})

    page.route("http://localhost/api/v1/notifications?*", listing)
    open_page("teacher", "/teacher/notifications")
    page.get_by_text("상담이 취소됐어요").first.click()
    page.wait_for_url(f"**/teacher/consults/{request_id}")


def test_home_counts_only_reply_drafts_as_reply_drafts(day):
    """홈 'AI 현황'의 답장 초안 수는 답장 초안 카드만 센다(상담 시간·규칙 제안 카드는 답장이 아니다)."""
    page, open_page, _ = day
    items = [dict(id=str(uuid4()), kind=kind, request_type=type_, child_name="하늘", is_urgent=False, inbox_filter="needs_review", teacher_tab="needs_review", home_tab=tab, is_closed=False)
             for kind, type_, tab in (("reply_draft", "inquiry", "send"), ("consult_slots", "consultation", "ask"), ("rule_proposal", None, None))]
    page.route("http://localhost/api/v1/cards?queue=teacher_now*", lambda r: r.fulfill(json=card_list(items,summary=dict(teacher_now=3))))
    open_page("teacher", "/teacher/home")
    summary = page.get_by_role("region", name="AI 현황")
    summary.get_by_role("button", name="보내기만").click()
    row = summary.get_by_role("link", name="하늘 문의 답장 보내기")
    row.wait_for()
    assert row.get_by_label("1건").count() == 1 and row.get_attribute("href") == f"/teacher/inbox/{items[0]['id']}"


def test_inbox_badge_is_never_negative(day):
    """알림장 초안을 막 만들어 반 알림장 수만 먼저 새로 읽혀도 받은함 숫자가 '-1'이 되지 않는다."""
    page, open_page, _ = day
    page.set_viewport_size({"width": 390, "height": 844})
    page.route("http://localhost/api/v1/cards?*", lambda r: r.fulfill(json=card_list([dict(kind="daily_note",request_type=None,inbox_filter="needs_review",teacher_tab=None,home_tab=None,is_closed=False)] if "kind=daily_note" in r.request.url else [],summary={})))
    with page.expect_response("**/cards?filter=needs_review&kind=daily_note*"):
        open_page("teacher", "/teacher/home")
    menu = page.get_by_role("navigation", name="주 메뉴")
    menu.get_by_role("link", name="알림장").get_by_text("1", exact=True).wait_for()  # 반 알림장 수를 읽었다
    assert menu.get_by_role("link", name="받은함").inner_text().strip() == "받은함"


def test_inbox_tab_counts_are_never_negative(day):
    """반 알림장이나 이어 갈 글이 목록보다 먼저 새로 읽혀도 받은함 위쪽 탭 숫자가 음수가 되지 않는다."""
    page, open_page, _ = day
    review = dict(id=str(uuid4()), version=1, kind="reply_draft", reason="[TEST]", allowed_actions=["create_followup"],
                  target=dict(work_type="consultation", source_kind="request", source_id=str(uuid4()), card_id=None))
    letter = dict(id=str(uuid4()), kind="reply_draft", request_id=review["target"]["source_id"], request_type="inquiry", title="[TEST] 문의", inbox_filter="in_progress", teacher_tab="needs_review", home_tab="ask", is_closed=False)

    def cards(route):
        url = route.request.url
        moved = "queue=teacher_now" in url or "filter=in_progress&page=1&size=100" in url  # 서버가 이어 갈 글을 선생님 차례에 포함한다
        route.fulfill(json=card_list([letter] if moved else [dict(kind="daily_note",request_type=None,inbox_filter="needs_review",teacher_tab=None,home_tab=None,is_closed=False)] if "kind=daily_note" in url else [],summary=dict(teacher_now=1)))

    page.route("http://localhost/api/v1/cards?*", cards)
    page.route("**/staff/reviews?*", lambda r: r.fulfill(json=dict(items=[review], total=1, page=1, size=100)))
    open_page("teacher", "/teacher/inbox")
    tabs = page.get_by_role("tablist", name="받은함 상태").get_by_role("tab")
    page.get_by_text("상담 이어 가기").wait_for()  # 이어 갈 글을 읽었다
    page.wait_for_load_state("networkidle")
    assert tabs.all_inner_texts() == ["선생님 차례\n1", "대기 중", "끝남"]


def test_typed_activity_stays_after_going_back_to_the_materials_step(day):
    """준비물을 다시 보러 자료 단계에 다녀오면 직접 쓴 활동이 말없이 지워졌다."""
    from playwright.sync_api import expect

    page, open_page, _ = day
    open_page("teacher", "/teacher/notes")
    page.get_by_role("button", name="활동 직접 쓰기").click()
    box = page.get_by_role("textbox", name="오늘 반 활동", exact=True)
    box.fill("[TEST] 오늘은 고래를 그렸어요.")
    page.get_by_role("button", name="알림장 자료", exact=True).click()
    page.get_by_role("button", name="활동 직접 쓰기").click()
    expect(box).to_have_value("[TEST] 오늘은 고래를 그렸어요.")


def test_double_tap_leaves_one_record_and_deleting_twice_is_not_a_failure(day, client, teacher):
    """단추가 잠기기 전에 두 번 눌린 것까지 재려고 한 순간에 클릭을 두 번 보낸다."""
    from playwright.sync_api import expect

    page, open_page, writes = day
    open_page("teacher", f"/teacher/child?id={seed.CHILD}")
    page.get_by_role("button", name="+ 기록").click()
    page.get_by_role("textbox", name="관찰 기록").fill("[TEST] 은색 별을 접었어요.")
    page.get_by_role("button", name="기록 저장", exact=True).evaluate("b => { b.click(); b.click(); }")
    page.get_by_text("1명 저장했어요").wait_for()
    assert [w[2]["once"] for w in writes if w[1].endswith("/records")] == [True, True]
    rows = client.get(f"{BASE}/classrooms/{seed.CLASS_STAR}/records", headers=teacher, params={"date": batch()["note_date"]}).json()["items"]
    assert [r["body"] for r in rows].count("[TEST] 은색 별을 접었어요.") == 1

    tones = [dict(id=7, kind="tone", content="[TEST] 짧게 써요", structured={}, reason_code=None, created_at="2026-12-29T00:00:00Z", source="memory")]
    page.route("**/api/v1/memories?*", lambda r: r.fulfill(json=dict(items=tones, total=len(tones))))

    def delete(route):
        found = bool(tones)
        tones.clear()
        route.fulfill(**(dict(status=204) if found else dict(status=404, json={"error": {"code": "NOT_FOUND", "message": "[TEST] 없음"}})))
    page.route("**/api/v1/memories/7", delete)
    open_page("teacher", "/teacher/memory")
    page.get_by_role("button", name="지우기", exact=True).evaluate("b => { b.click(); b.click(); }")
    expect(page.get_by_text("[TEST] 짧게 써요")).to_have_count(0)
    expect(page.get_by_text("지우지 못했어요")).to_have_count(0)
