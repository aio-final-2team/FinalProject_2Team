"""[TEST] 선생님이 확인할 까닭을 읽고, 빠진 준비물을 직접 써 넣는 두 화면을 빌드한 웹으로 눌러 본다. 모의 서버."""

from uuid import uuid4

import pytest

from app.mock import seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_daily_notes import batch
from tests.integration.api.test_day_note_screens import day as day
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

DAY = "[TEST] 물감 놀이를 했어요. 토욜 아침에 만나요."
CHILD = "[TEST] 블록을 높이 쌓았어요. 낮잠은 못 잤어요."
SUPPLIES = "[TEST] 물통을 보내 주세요."


def check(item_key, kind, problem, action, sentence=None):
    return dict(id=str(uuid4()), item_key=item_key, kind=kind, problem=f"[TEST] {problem}", action=f"[TEST] {action}",
                sentence=sentence, request_id=None)


@pytest.fixture
def note(day, client, teacher):
    """준비물과 식사 줄이 없는 알림장. 두 줄에는 확인이 셋, 줄이 없는 확인이 둘 있다."""
    created = client.post(f"{BASE}/daily-notes/drafts", headers=teacher, json={
        **batch(), "activities": "[TEST] 산책", "supplies": "", "child_memos": []})
    assert created.status_code == 202, created.text
    found, = [n for n in store.state().notes.values() if n.child_id == seed.CHILD]
    found.content["items"] = [dict(key=key, label=label, value=value, source=dict(type="teacher_input"))
                              for key, label, value in (("day", "오늘 하루", DAY), ("child", "아이 메모", CHILD))]
    found.status = "needs_check"
    found.open_checks = [
        check("supplies", "date_check", "준비물을 확인하지 못했어요.", "챙길 것을 적어 주세요."),
        check("child", "sensitive", "걱정할 수 있는 말이에요.", "보내도 되는지 봐 주세요.", "낮잠은 못 잤어요."),
        check("meal", "date_check", "식단을 확인하지 못했어요.", "식단표를 봐 주세요."),
        check("day", "date_check", "쉬는 날에 오라는 말이에요.", "날짜를 고쳐 주세요.", "토욜 아침에 만나요."),
        check("child", "other_child", "다른 아이 이야기 같아요.", "누구 이야기인지 봐 주세요."),
    ]
    return found


def in_order(*parts):
    """화면에 하나씩만 있고, 적은 차례대로 위에서 아래로 놓였는지."""
    for part in parts:
        part.wait_for()
    tops = [part.bounding_box()["y"] for part in parts]
    assert tops == sorted(tops) and len(set(tops)) == len(tops), tops


def shown_once(page, checks):
    """까닭과 할 일이 화면 전체에서 빠짐없이 한 번씩만 보이는지."""
    from playwright.sync_api import expect

    for c in checks:
        expect(page.get_by_text(c["problem"])).to_have_count(1)
        expect(page.get_by_text(c["action"])).to_have_count(1)


def gone(page, problem):
    from playwright.sync_api import expect

    expect(page.get_by_text(problem)).to_have_count(0)


def patches(writes, note):
    return [body for method, path, body in writes if method == "PATCH" and path == f"{BASE}/daily-notes/{note.id}"]


def open_new(day, note):
    """지금 화면(/teacher/notes/check). 먼저 확인할 첫 아이는 누르지 않아도 펼쳐져 있다."""
    page, open_page, _ = day
    open_page("teacher", "/teacher/notes/check")
    children = page.get_by_role("region", name="아이별 확인 사유")
    panel = children.locator("section")
    panel.get_by_text(note.open_checks[0]["problem"], exact=True).wait_for()
    return page, panel


def open_old(day, note):
    """옛 화면(/teacher/old/notes/{id})을 연다."""
    page, open_page, _ = day
    open_page("teacher", f"/teacher/old/notes/{note.id}")
    page.get_by_role("heading", name="보호자에게 이렇게 보여요").wait_for()
    return page


@pytest.mark.parametrize("width", [390, 1280])
def test_new_screen_puts_each_reason_under_its_line(day, note, width):
    page, _, _ = day
    page.set_viewport_size(dict(width=width, height=844))
    page, panel = open_new(day, note)
    supplies, nap, meal, closed, other = [panel.get_by_text(c["problem"], exact=True) for c in note.open_checks]
    # 초안은 누르지 않아도 입력칸에 들어 있다.
    assert panel.get_by_role("textbox", name="오늘 하루 문장").input_value() == DAY
    assert panel.get_by_role("textbox", name="아이 메모 문장").input_value() == CHILD
    in_order(panel.get_by_role("textbox", name="오늘 하루 문장"), closed, panel.get_by_role("textbox", name="아이 메모 문장"), nap, other,
             panel.get_by_role("textbox", name="준비물 쓰기"), supplies, meal)
    shown_once(page, note.open_checks)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_new_screen_row_repeats_the_reason_only_when_folded(day, note):
    from playwright.sync_api import expect

    other = next(n for n in store.state().notes.values() if n.child_id != note.child_id)
    other.status = "needs_check"
    other.open_checks = [check("day", "sensitive", "[TEST] 둘째 아이 까닭이에요.", "[TEST] 둘째 할 일")]
    page, open_page, _ = day
    open_page("teacher", "/teacher/notes/check")
    rows = page.get_by_role("region", name="아이별 확인 사유").get_by_role("button")
    folded = rows.and_(page.get_by_role("button", expanded=False))
    # 한 아이만 펼쳐져 있고, 다른 아이를 누르면 그 아이로 옮겨 간다.
    expect(folded).to_have_count(1)
    if note.open_checks[0]["problem"] in folded.inner_text():
        folded.click()
    expect(folded).to_contain_text("[TEST] 둘째 아이 까닭이에요.")
    shown_once(page, note.open_checks)
    folded.click()
    expect(folded).to_contain_text(f"{note.open_checks[0]['problem']} 외 4건")
    # 짚은 것이 없는 아이는 따로 묶고, 확인이 남으면 보낼 수 없다.
    expect(page.get_by_role("button", name="명에게 보내기")).to_be_disabled()


def test_new_screen_writes_the_missing_supplies(day, note):
    page, panel = open_new(day, note)
    field = panel.get_by_role("textbox", name="준비물 쓰기")
    field.fill("[TEST] 버릴 글")
    panel.get_by_role("button", name="되돌리기").click()
    assert field.input_value() == ""
    panel.get_by_role("button", name="확인했어요", exact=True).wait_for()
    field.fill(SUPPLIES)
    checks = list(note.open_checks)
    # 이 화면의 저장은 그 아이 확인을 함께 닫는다. 화면에 안 보인 확인을 닫지는 않는다.
    assert all(panel.get_by_text(c["problem"], exact=True).is_visible() for c in checks)
    panel.get_by_role("button", name="고친 대로 저장").click()
    gone(page, checks[0]["problem"])
    sent, = patches(day[2], note)
    assert sent["confirm"] is True and sent["resolved_checks"] == [c["id"] for c in checks]
    assert [(line["key"], line["value"]) for line in note.content["items"]] == [("day", DAY), ("child", CHILD), ("supplies", SUPPLIES)]
    assert note.content["items"][-1]["source"] == {"type": "teacher_input"}
    assert note.status == "ready" and note.open_checks == []


@pytest.mark.parametrize("width", [390, 1280])
def test_old_screen_shows_every_reason(day, note, width):
    page, _, _ = day
    page.set_viewport_size(dict(width=width, height=844))
    page = open_old(day, note)
    supplies, nap, meal, closed, other = [page.get_by_text(c["problem"], exact=True) for c in note.open_checks]
    # 옛 화면은 짚은 문장이 있는 확인만 그 줄 아래에 두고, 나머지는 맨 위에 모은다.
    in_order(supplies, meal, other, page.get_by_role("heading", name="보호자에게 이렇게 보여요"),
             page.get_by_text(DAY, exact=True), closed, page.get_by_text(CHILD, exact=True), nap)
    shown_once(page, note.open_checks)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_old_screen_writes_the_missing_supplies_and_keeps_other_reasons(day, note):
    page = open_old(day, note)
    missing, *others = list(note.open_checks)
    fix = page.get_by_text(missing["problem"], exact=True).locator("xpath=ancestor::div[.//button][1]").get_by_role("button", name="직접 고치기")
    field = page.get_by_role("textbox", name="준비물 고치기")
    fix.click()
    field.fill("[TEST] 버릴 글")
    page.get_by_role("button", name="취소", exact=True).click()
    field.wait_for(state="detached")
    assert not page.get_by_text("준비물", exact=True).count()
    fix.click()
    assert field.input_value() == ""
    field.fill(SUPPLIES)
    page.get_by_role("button", name="저장", exact=True).click()
    gone(page, missing["problem"])
    in_order(page.get_by_text(DAY, exact=True), page.get_by_text(CHILD, exact=True), page.get_by_text(SUPPLIES, exact=True))
    assert all(page.get_by_text(c["problem"], exact=True).is_visible() for c in others)
    sent, = patches(day[2], note)
    assert sent["resolved_checks"] == [missing["id"]] and not sent.get("confirm")
    assert [(line["key"], line["value"]) for line in note.content["items"]] == [("day", DAY), ("child", CHILD), ("supplies", SUPPLIES)]
    assert note.open_checks == others and note.status == "needs_check"
