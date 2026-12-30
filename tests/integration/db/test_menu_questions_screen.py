"""[TEST] 식단을 올린 원장이 알레르기 물음에 답하고 식단을 고치는 화면을 PostgreSQL 위에서 눌러 본다. AI 답은 대역이에요."""

from pathlib import Path
from urllib.parse import urlsplit

import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.documents import menu_check
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.db.test_doc_compare import NEW, OLD, reader as reader, upload
from tests.integration.db.test_menu_questions import BASE, asked as asked, auth, day, lunch, remember

WHEN = f"{day().month}/{day().day}"
QUOTE = f"{WHEN} 점심은 떡볶이⑥, 미역국⑤, 잡채⑤"


@pytest.fixture
def client(db_client):
    return db_client


@pytest.fixture
def screen(web, client, seeded_db, asked, monkeypatch):
    page, open_page, _, _ = web

    def forward(route):
        req, url = route.request, urlsplit(route.request.url)
        if url.path.endswith("/stream") or url.path.endswith("/telemetry/screens"):
            return route.fulfill(status=204)
        res = client.request(req.method, url.path, params=url.query, content=req.post_data, headers={
            "Authorization": req.headers.get("authorization", ""), "Content-Type": "application/json"})
        return route.fulfill(status=res.status_code, body=res.content if res.status_code != 204 else b"",
                             content_type=res.headers.get("content-type", "application/json"))

    page.route("http://localhost/api/**", forward)

    def show(*foods, more=""):
        """원문에는 셋이 적혔는데 foods만 읽힌 자료를 올리고 연다. more는 식단 뒤에 이어지는 글이다. 뒤의 함수는 서버에 남은 음식별 답이다."""
        row = lunch(0, *((name, [number]) for name, _, number in foods))
        row["evidence"] = {"lines": [dict(when=WHEN, label="점심", quote=QUOTE)]}
        for dish, (_, mark, _) in zip(row["dishes"], foods, strict=True):
            dish["marks"] = mark
        monkeypatch.setattr(menu_check, "extract", lambda **data: [row])
        with seeded_db.begin() as conn:
            conn.execute(text("DELETE FROM menu_book"))
        doc = client.post(BASE + "/documents", headers=auth(seed.DIRECTOR),
                          files={"file": ("[TEST] 식단.txt", (QUOTE + more).encode(), "text/plain")},
                          data={"visibility": "all", "doc_type": "menu", "effective_from": str(day())}).json()["document"]
        open_page("director", f"/director/class/{doc['id']}")

        def answers():
            found = client.get(f"{BASE}/documents/{doc['id']}", headers=auth(seed.DIRECTOR)).json()["document"]["menu_review"]
            [kiwi] = found["questions"]
            return {f["name"]: f["answer"] for f in kiwi["foods"]}

        return page, page.get_by_role("region", name="알레르기 확인"), page.get_by_role("region", name="식단 확인"), answers

    return show


def food(sheet, name):
    """추천이거나 하나뿐인 음식은 단추 둘이 붙은 묶음이에요."""
    return sheet.get_by_role("group", name=name, exact=True)


def test_untouched_foods_stay_unknown_and_come_back(screen):
    page, sheet, menu, answers = screen(("떡볶이", "⑥", 6), ("미역국", "⑤", 5))
    assert sheet.get_by_role("button", name="한 번에 저장").is_disabled()  # 아무것도 안 누르면 저장할 것이 없어요
    sheet.get_by_role("checkbox", name="떡볶이").check()
    sheet.get_by_text("아직 모름 1개는 다음에 다시 물어볼게요.").wait_for()
    sheet.get_by_role("button", name="한 번에 저장").click()
    page.get_by_role("button", name="알레르기 물음 1개").click()
    assert answers() == {"떡볶이": "yes", "미역국": "unknown"}
    assert "미역국" in sheet.locator("label").first.inner_text()  # 답이 필요한 음식이 먼저예요


def test_the_rest_can_be_answered_at_once_and_taken_back_and_an_added_food_waits(screen, seeded_db):
    remember(seeded_db, "달걀 알레르기", items=["달걀"])  # 번호로 가리는 품목이라 새 음식 이름은 AI가 읽어야 해요
    page, sheet, menu, answers = screen(("떡볶이", "⑥", 6), ("미역국", "⑤", 5))
    sheet.get_by_role("button", name="2개 모두 안 들어가요").click()
    sheet.get_by_role("button", name="2개 ‘안 들어가요’ 되돌리기").click()
    sheet.get_by_text("아직 모름 2개는").wait_for()
    sheet.get_by_role("checkbox", name="떡볶이").check()
    sheet.get_by_role("button", name="나머지 1개에는 안 들어가요").click()
    sheet.get_by_role("button", name="한 번에 저장").click()
    page.get_by_role("button", name="알레르기 확인함").wait_for()
    assert answers() == {"떡볶이": "yes", "미역국": "no"}
    menu.get_by_text("스케줄 에이전트가 읽은 식단").click()
    menu.locator("summary").nth(1).click()
    menu.get_by_role("button", name="+ 음식 추가").click()
    menu.get_by_label("음식", exact=True).last.fill("잡채")
    menu.get_by_label("표시 원문", exact=True).last.fill("⑤")
    menu.get_by_role("button", name="식단 확인", exact=True).click()
    sheet.get_by_role("checkbox", name="잡채").wait_for()
    rows = [row.replace("\n", " ") for row in sheet.locator("label").all_inner_texts()]
    assert [(name in row, state in row) for row, name, state in zip(rows, ("잡채", "떡볶이", "미역국"), ("아직 모름", "들어가요", "안 들어가요"))] == [(True, True)] * 3
    assert answers() == {"떡볶이": "yes", "미역국": "no", "잡채": None}
    sheet.get_by_role("button", name="나중에").click()
    page.get_by_role("button", name="알레르기 물음 1개").wait_for()


@pytest.mark.parametrize("choice,saved", [("들어가요", "yes"), ("안 들어가요", "no")])
def test_a_renamed_food_does_not_take_the_old_answer(screen, choice, saved):
    page, sheet, menu, answers = screen(("떡볶이", "⑥", 6))
    food(sheet, "떡볶이").get_by_role("button", name=choice, exact=True).click()
    sheet.get_by_role("button", name="한 번에 저장").click()
    page.get_by_role("button", name="알레르기 확인함").wait_for()
    assert answers() == {"떡볶이": saved}
    menu.get_by_text("스케줄 에이전트가 읽은 식단").click()
    menu.locator("summary").nth(1).click()
    menu.get_by_label("음식", exact=True).fill("잡채")
    menu.get_by_label("표시 원문", exact=True).fill("⑤")
    menu.get_by_role("button", name="식단 확인", exact=True).click()
    folded = page.get_by_role("button", name="알레르기 물음 1개")
    folded.or_(food(sheet, "잡채")).wait_for()  # 접혀 있든 펴져 있든 답이 필요하다고 보여요
    if folded.count():
        folded.click()
    assert "아직 모름" in food(sheet, "잡채").inner_text()
    assert answers() == {"잡채": None}


@pytest.mark.parametrize("width,scale", [(390, 1), (390, 2), (1280, 1)])
def test_a_long_list_fits_a_phone_and_large_letters(screen, width, scale):
    """음식 스물넷. AI가 짚은 과일화채는 맨 위에 있고 한 번에 답하는 단추로는 안 바뀌어요."""
    foods = [("과일화채", "", 5), *((f"{name}{n}", "", 5) for n in range(1, 6) for name in ("현미밥", "된장국", "생선구이", "배추김치")), ("감자채볶음", "", 5), ("귤", "", 5), ("떡", "", 5)]
    page, sheet, menu, answers = screen(*foods)
    page.set_viewport_size({"width": width, "height": 844})
    page.evaluate("scale => { document.documentElement.style.fontSize = `${16 * scale}px`; }", scale)
    first = sheet.get_by_role("group", name="과일화채", exact=True)
    first.get_by_text("들어갈 것 같아요").wait_for()
    first.scroll_into_view_if_needed()
    Path("shots").mkdir(exist_ok=True)
    page.screenshot(path=f"shots/allergy_top_{width}_{scale}.png")
    bulk = sheet.get_by_role("button", name="나머지 23개에는 안 들어가요")
    bulk.scroll_into_view_if_needed()
    bulk.click()
    page.wait_for_timeout(600)
    assert sheet.get_by_role("button", name="한 번에 저장").is_enabled()
    page.screenshot(path=f"shots/allergy_end_{width}_{scale}.png")
    assert "아직 모름" in first.inner_text() and sheet.get_by_text("아직 모름 1개는").count() == 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    first.get_by_role("button", name="들어가요", exact=True).click()
    sheet.get_by_role("button", name="한 번에 저장").click()
    page.get_by_role("button", name="알레르기 확인함").wait_for()
    assert sorted(answers().values()) == ["no"] * 23 + ["yes"] and answers()["과일화채"] == "yes"


def test_the_disagreeing_line_the_allergy_question_and_the_menu_wait_on_one_page(reader, screen, client):
    upload(client, OLD)
    page, sheet, menu, answers = screen(("떡볶이", "⑥", 6), more="\n" + NEW)
    pick = page.get_by_role("region", name="재롱잔치 맞는 쪽 고르기")
    for card in (pick, sheet, menu):
        card.wait_for()
    food(sheet, "떡볶이").get_by_role("button", name="들어가요", exact=True).click()
    pick.get_by_role("button", name="새 자료가 맞아요").click()
    chosen = page.get_by_text("재롱잔치 · 새 자료가 맞다고 정했어요")
    chosen.wait_for()
    assert food(sheet, "떡볶이").get_by_role("button", name="들어가요", exact=True).get_attribute("aria-pressed") == "true"  # 맞는 쪽을 골라도 표시해 둔 답이 안 지워져요
    sheet.get_by_role("button", name="한 번에 저장").click()
    page.get_by_role("button", name="알레르기 확인함").wait_for()
    menu.get_by_text("스케줄 에이전트가 읽은 식단").click()
    menu.get_by_role("button", name="식단 확인", exact=True).click()
    menu.get_by_text("확인함", exact=True).wait_for()
    assert chosen.is_visible() and page.get_by_role("button", name="알레르기 확인함").is_visible()
    assert answers() == {"떡볶이": "yes"}
