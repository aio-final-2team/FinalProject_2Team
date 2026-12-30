"""[TEST] 원장 화면: 어느 글에든 한마디 남기기, 맡은 답장 고치기, 지난 날 귀가 요청 나누기를 눌러서 봐요."""
import os
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest

from app.mock import seed, store
from tests.integration.api import test_care_requests as care
from tests.integration.api.helpers import BASE
from tests.integration.api.test_cards import create, detail
from tests.integration.api.test_day_note_screens import day as day
from tests.integration.api.test_director_note import NOTE, leave
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

DRAFT = "[TEST] 내일 준비물은 물통이에요."
SHOTS = Path(__file__).resolve().parents[3] / "Docs/QA/assets/화면/2026-12-30_원장_한마디"
PHASE = os.getenv("DIRECT_SCREENSHOT_PHASE", "after")
both = pytest.mark.parametrize("width", [390, 1280])


def shot(page, name, width):
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.wait_for_timeout(500)
    page.screenshot(path=str(SHOTS / f"{PHASE}_{name}_{width}.png"))
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def inquiry(client, parent, teacher, **draft):
    rid, cid = create(client, parent, teacher, type="inquiry", body="[TEST] 내일 준비물을 알려 주세요.")
    store.state().cards[UUID(cid)].draft.update(text=DRAFT, no_evidence=False, **draft)
    return rid, cid


@both
def test_director_leaves_a_note_on_an_ordinary_post(day, client, parent, teacher, director, width):
    from playwright.sync_api import expect
    page, open_page, writes = day
    page.set_viewport_size(dict(width=width, height=900))
    _, cid = inquiry(client, parent, teacher)
    open_page("director", f"/director/inbox/{cid}")
    button = page.get_by_role("button", name="지시 남기기", exact=True)
    expect(button).to_be_visible()
    shot(page, "글", width)
    button.click()
    page.get_by_role("dialog").locator("textarea").fill(NOTE)
    page.get_by_role("dialog").get_by_role("button", name="남기기", exact=True).click(delay=300)
    if PHASE == "before":
        return shot(page, "남긴_뒤", width)
    expect(page.get_by_text("지시를 남겼어요", exact=True)).to_be_visible()
    expect(page.get_by_text("보호자께는 아직 답이 안 갔어요.", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="지시 고치기", exact=True)).to_be_visible()
    shot(page, "남긴_뒤", width)
    page.get_by_role("button", name="지시 고치기", exact=True).click()
    box = page.get_by_role("dialog").locator("textarea")
    expect(box).to_have_value(NOTE)
    box.fill(NOTE + " 사진도요.")
    page.get_by_role("dialog").get_by_role("button", name="남기기", exact=True).click(delay=300)
    expect(page.get_by_text("지시를 고쳤어요", exact=True)).to_be_visible()
    assert "직접 답을 써 주세요" not in page.locator("main").inner_text()
    open_page("teacher", f"/teacher/inbox/{cid}")
    expect(page.get_by_text(NOTE + " 사진도요.", exact=False).first).to_be_visible()
    shot(page, "담임이_연_글", width)


def test_teacher_is_told_that_the_director_spoke(day, client, parent, teacher, director):
    from playwright.sync_api import expect
    if PHASE == "before":
        pytest.skip("고치기 전에는 원장이 이 글에 말을 남길 수 없어요")
    page, open_page, writes = day
    page.set_viewport_size(dict(width=390, height=900))
    rid, cid = inquiry(client, parent, teacher)
    open_page("teacher", f"/teacher/inbox/{cid}")
    field = page.get_by_role("textbox", name="답장 내용", exact=True)
    field.fill(DRAFT + " 모자도 챙겨 주세요.")
    assert leave(client, director, cid, detail(client, director, cid)["card"]["version"]).status_code == 200
    page.get_by_role("button", name="보내기", exact=True).click()
    expect(page.get_by_role("alert").filter(has_text="원장님이 이 글에 말을 남겼어요")).to_be_visible()
    shot(page, "담임_알림", 390)
    expect(page.get_by_text(NOTE, exact=False).first).to_be_visible()
    expect(field).to_have_value(DRAFT + " 모자도 챙겨 주세요.")  # 쓰던 답은 그대로예요.
    assert not [m for m in client.get(f"{BASE}/requests/{rid}", headers=parent).json()["messages"] if "모자" in m["body"]]


@both
def test_director_can_fix_a_draft_that_failed_the_check(day, client, parent, teacher, director, width):
    from playwright.sync_api import expect
    page, open_page, writes = day
    page.set_viewport_size(dict(width=width, height=900))
    rid, cid = inquiry(client, parent, teacher)
    card = store.state().cards[UUID(cid)]
    card.assignee_id = store.state().requests[UUID(rid)].assignee_id = seed.DIRECTOR
    card.check_result, card.check_attempts = dict(passed=False, issues=["[TEST] 준비물이 자료와 달라요"], attempt=1), 1
    open_page("director", f"/director/inbox/{cid}")
    page.get_by_role("button", name="초안 고쳐 쓰기", exact=True).click()
    shot(page, "맡은_답장", width)
    if PHASE == "before":
        return
    field = page.get_by_role("textbox", name="고치기", exact=False)
    expect(field).to_be_focused()
    field.fill("[TEST] 내일은 준비물이 없어요.")
    page.get_by_role("button", name="승인하고 보내기", exact=True).click()
    with page.expect_response(f"**/api/v1/cards/{cid}/decisions", timeout=15000) as saved:  # 되돌릴 수 있게 5초 뒤에 나가요.
        page.get_by_role("dialog").get_by_role("button", name="보내기", exact=True).click(delay=500)
    assert saved.value.status == 200
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["messages"][-1]["body"] == "[TEST] 내일은 준비물이 없어요."


@both
def test_past_pickup_is_kept_apart_from_today(day, client, parent, teacher, director, width):
    from playwright.sync_api import expect
    page, open_page, writes = day
    page.set_viewport_size(dict(width=width, height=900))
    today = store.now().date()
    made = {}
    for name, ago in (("오늘", 0), ("지난", 6), ("다음", -3), ("거절", 0)):
        made[name] = care.create(client, parent, "pickup", body=f"[TEST] {name} 데리러 가요").json()["request"]["id"]
        assert care.decide(client, teacher, made[name], *(("reject",) if name == "거절" else ()),
                           **(dict(reason_text="[TEST] 못 해요") if name == "거절" else dict(pickup_guardian_id=str(seed.PARENT)))).status_code == 200
        store.state().requests[UUID(made[name])].care_date = today - timedelta(days=ago)
    # 모의 원에는 원래 있던 요청도 있어요. 화면이 세는 수를 서버 목록의 할 날로 견줘요.
    left = [c for c in client.get(f"{BASE}/care-requests?size=100", headers=director).json()["items"] if c["status"] in ("received", "assigned")]
    now, late = (sum(when(c["care_date"]) for c in left) for when in (lambda d: d == str(today), lambda d: d < str(today)))
    late_pickup = sum(c["type"] == "pickup" and c["care_date"] < str(today) for c in left)
    assert now and late and now + late < len(left)
    open_page("director", "/director/overview")
    link = page.locator('a[href="/director/care"]')
    expect(link).to_be_visible()
    if PHASE == "after":
        expect(link).to_contain_text(f"오늘 귀가·투약 대기 {now}건")
        expect(link).to_contain_text(f"지난 날 못 마친 요청이 {late}건 있어요")
    link.evaluate("e => e.scrollIntoView({block: 'center'})")
    shot(page, "대기_수", width)
    link.click()
    expect(page.get_by_text("[TEST] 오늘 데리러 가요")).to_be_visible()
    if PHASE == "before":
        return shot(page, "귀가_목록", width)
    past = page.get_by_text("[TEST] 지난 데리러 가요")
    expect(past).to_have_count(0)
    page.get_by_role("button", name=f"지난 날 못 마친 요청 {late_pickup}건").click()
    expect(past).to_be_visible()
    shot(page, "귀가_목록", width)
    before = (today - timedelta(days=6))
    row = page.locator(f"#care-request-{made['지난']}")
    expect(row).to_contain_text(f"{before.month}월 {before.day}일")
    row.get_by_role("button", name="인계했어요", exact=True).click()
    sheet = page.get_by_role("dialog")
    expect(sheet).to_contain_text("실제로 인계했을 때만 눌러 주세요")
    shot(page, "지난_요청_확인", width)
    assert not [w for w in writes if w[1].endswith("/care-decisions")]  # 날짜를 읽기 전에는 아무것도 보내지 않아요.
    sheet.get_by_role("button", name="인계했어요", exact=True).click(delay=300)
    expect(page.get_by_text("인계를 기록했어요", exact=True)).to_be_visible()
    assert [w[1] for w in writes if w[1].endswith("/care-decisions")] == [f"{BASE}/requests/{made['지난']}/care-decisions"]
