"""[TEST] 식단을 올린 원장이 알레르기 물음에 답하고 식단을 고치는 화면을 PostgreSQL 위에서 눌러 본다. AI 답은 대역이에요."""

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


def test_answers_stay_and_only_the_added_food_waits(screen, seeded_db):
    remember(seeded_db, "달걀 알레르기", items=["달걀"])  # 번호로 가리는 품목이라 새 음식 이름은 AI가 읽어야 해요
    page, sheet, menu, answers = screen(("떡볶이", "⑥", 6), ("미역국", "⑤", 5))
    sheet.get_by_role("checkbox", name="떡볶이").check()
    sheet.get_by_role("button", name="한 번에 저장").click()
    page.get_by_role("button", name="알레르기 확인함").click()
    assert [sheet.get_by_role("checkbox", name=name).is_checked() for name in ("떡볶이", "미역국")] == [True, False]
    assert answers() == {"떡볶이": "yes", "미역국": "no"}
    menu.get_by_text("스케줄 에이전트가 읽은 식단").click()
    menu.locator("summary").nth(1).click()
    menu.get_by_role("button", name="+ 음식 추가").click()
    menu.get_by_label("음식", exact=True).last.fill("잡채")
    menu.get_by_label("표시 원문", exact=True).last.fill("⑤")
    menu.get_by_role("button", name="식단 확인", exact=True).click()
    sheet.get_by_role("checkbox", name="잡채").wait_for()
    assert not page.get_by_text("알레르기 물음을 준비하는 중").count()
    assert "잡채" in sheet.locator("label", has_text="답이 필요해요").inner_text()  # 이미 답한 음식에는 안 붙어요
    assert "잡채" in sheet.locator("label").first.inner_text()
    assert [sheet.get_by_role("checkbox", name=name).is_checked() for name in ("떡볶이", "미역국", "잡채")] == [True, False, False]
    assert answers() == {"떡볶이": "yes", "미역국": "no", "잡채": None}
    sheet.get_by_role("button", name="나중에").click()
    page.get_by_role("button", name="알레르기 물음 1개").wait_for()


@pytest.mark.parametrize("choice", ["떡볶이", "모르겠어요"])
def test_a_renamed_food_does_not_take_the_old_answer(screen, choice):
    page, sheet, menu, answers = screen(("떡볶이", "⑥", 6))
    sheet.get_by_role("checkbox", name=choice).check()
    sheet.get_by_role("button", name="한 번에 저장").click()
    page.get_by_role("button", name="알레르기 확인함").wait_for()
    menu.get_by_text("스케줄 에이전트가 읽은 식단").click()
    menu.locator("summary").nth(1).click()
    menu.get_by_label("음식", exact=True).fill("잡채")
    menu.get_by_label("표시 원문", exact=True).fill("⑤")
    menu.get_by_role("button", name="식단 확인", exact=True).click()
    folded, food = page.get_by_role("button", name="알레르기 물음 1개"), sheet.get_by_role("checkbox", name="잡채")
    folded.or_(food).wait_for()  # 접혀 있든 펴져 있든 답이 필요하다고 보여요
    if folded.count():
        folded.click()
    assert not food.is_checked() and not sheet.get_by_role("checkbox", name="모르겠어요").is_checked()
    assert answers() == {"잡채": None}
    sheet.get_by_role("button", name="한 번에 저장").click()
    page.get_by_role("button", name="알레르기 확인함").wait_for()
    assert answers() == {"잡채": "no"}


def test_the_disagreeing_line_the_allergy_question_and_the_menu_wait_on_one_page(reader, screen, client):
    upload(client, OLD)
    page, sheet, menu, answers = screen(("떡볶이", "⑥", 6), more="\n" + NEW)
    pick = page.get_by_role("region", name="재롱잔치 맞는 쪽 고르기")
    for card in (pick, sheet, menu):
        card.wait_for()
    sheet.get_by_role("checkbox", name="떡볶이").check()
    pick.get_by_role("button", name="새 자료가 맞아요").click()
    chosen = page.get_by_text("재롱잔치 · 새 자료가 맞다고 정했어요")
    chosen.wait_for()
    assert sheet.get_by_role("checkbox", name="떡볶이").is_checked()  # 맞는 쪽을 골라도 표시해 둔 답이 안 지워져요
    sheet.get_by_role("button", name="한 번에 저장").click()
    page.get_by_role("button", name="알레르기 확인함").wait_for()
    menu.get_by_text("스케줄 에이전트가 읽은 식단").click()
    menu.get_by_role("button", name="식단 확인", exact=True).click()
    menu.get_by_text("확인함", exact=True).wait_for()
    assert chosen.is_visible() and page.get_by_role("button", name="알레르기 확인함").is_visible()
    assert answers() == {"떡볶이": "yes"}
