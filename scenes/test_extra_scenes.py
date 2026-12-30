"""[TEST] 긴급 카드의 까닭 줄과 앞날 준비물 답을 빌드한 웹에서 찍는다. 가상 자료와 가짜 AI만 쓴다."""
import os
from pathlib import Path

import pytest

from tests.integration.api.test_buddy_ask import planner as planner, say
from tests.integration.api.test_cards import create, detail
from tests.integration.api.test_day_note_screens import day as day
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_parent_tour import tour as tour

OUT = Path(os.environ["SCENES_OUT"])
OUT.mkdir(parents=True, exist_ok=True)


@pytest.mark.parametrize("width", [390, 1280])
def test_urgent_card(day, client, parent, teacher, director, width):
    from app.mock import store
    from uuid import UUID
    page, open_page, _ = day
    page.set_viewport_size(dict(width=width, height=900))
    rid, cid = create(client, parent, teacher, type="inquiry", body="[TEST] 아이가 다쳤어요. 확인 부탁드려요")
    reason = detail(client, teacher, cid)["card"]["draft"]["risk_reason"]
    report = next(str(c.id) for c in store.cards_of(UUID(rid)) if c.kind == "director_report")
    for role, path in (("teacher", f"/teacher/old/inbox/{cid}"), ("teacher", f"/teacher/inbox/{cid}"), ("director", f"/director/inbox/{report}")):
        open_page(role, path)
        page.get_by_text("다쳤어요", exact=False).locator("visible=true").first.wait_for()
        page.wait_for_load_state("networkidle")
        name = path.strip("/").replace("/", "_").rsplit("_", 1)[0]
        page.screenshot(path=str(OUT / f"urgent_{name}_{width}.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if path != f"/teacher/inbox/{cid}":
            assert reason in page.locator("body").inner_text(), (reason, page.locator("body").inner_text())


@pytest.mark.parametrize("filled", [True, False])
def test_supplies_for_a_coming_day(tour, planner, monkeypatch, filled):
    from datetime import timedelta
    from app.core.parent_ask import kst_today
    from app.modules.daily_notes import parent_supplies
    page, seen = tour
    soon = kst_today() + timedelta(days=9)
    when = soon.isoformat()
    planner.plans["준비물"] = {"look": [{"what": "supplies", "from": when, "to": when, "need": when}], "send": None, "risk_level": "normal"}
    if filled:
        monkeypatch.setattr(parent_supplies, "find", lambda user, child_id, date: dict(date=date, items=[dict(
            document_title="[TEST] 1월 월간 일정", lines=["1/04~1/08은 겨울 생활입니다.", "- **준비물은 물통·원 가방입니다.**"])]))
    page.goto("http://localhost/parent/buddy")
    say(page, f"[TEST] {soon.month}월 {soon.day}일 준비물이 뭐예요?")
    text = "준비물은 물통·원 가방입니다." if filled else "준비물은 통신문과 일정표에 아직 없어요."
    page.get_by_text(text, exact=False).first.wait_for()
    page.wait_for_load_state("networkidle")
    width = page.viewport_size["width"]
    page.screenshot(path=str(OUT / f"supplies_{'filled' if filled else 'empty'}_{width}.png"), full_page=True)
    assert "아직 기록이 없는 날이에요." not in page.locator("body").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not seen["console"] and not seen["http"], (seen["console"], seen["http"])


def paper():
    """휴대폰으로 찍은 종이처럼 크고 자글자글한 그림(가짜 안내문)."""
    from io import BytesIO
    from PIL import Image, ImageDraw
    noise = Image.effect_noise((3000, 4000), 60).convert("L").point(lambda v: 170 + v // 4)
    image = Image.merge("RGB", (noise, noise, noise))
    draw = ImageDraw.Draw(image)
    for row in range(30):
        draw.text((200, 200 + row * 110), f"[TEST] 1 / 7  {row}", fill="black", font_size=70)
    out = BytesIO()
    image.save(out, "JPEG", quality=97)
    return out.getvalue()


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("role", ["teacher", "director"])
def test_paper_photo_is_shrunk_and_the_failure_is_told(day, client, width, role):
    import re
    from io import BytesIO
    from PIL import Image
    from playwright.sync_api import expect
    page, open_page, _ = day
    page.set_viewport_size(dict(width=width, height=900))
    sent = []

    def upload(route):
        if route.request.method != "POST":
            return route.fallback()
        sent.append(route.request.post_data_buffer)
        res = client.request("POST", "/api/v1/documents", content=sent[-1], headers={
            "Authorization": route.request.headers["authorization"], "Content-Type": route.request.headers["content-type"]})
        return route.fulfill(status=res.status_code, body=res.content, content_type="application/json")

    page.route(re.compile(r"/api/v1/documents$"), upload)
    open_page(role, "/teacher/notices" if role == "teacher" else "/director/overview")
    page.get_by_role("button", name="자료 올리기").first.click()
    sheet = page.get_by_role("dialog")
    sheet.get_by_text("찍은 서류를 올릴 수 있어요", exact=False).first.wait_for()
    page.wait_for_timeout(500)
    page.screenshot(path=str(OUT / f"upload_{role}_{width}_1.png"))
    original = paper()
    assert len(original) > 2 * 1024 * 1024
    sheet.locator("input[type=file]").set_input_files(dict(name="[TEST] 안내문.jpg", mimeType="image/jpeg", buffer=original))
    sheet.get_by_text("[TEST] 안내문.jpg", exact=True).first.wait_for(timeout=30000)
    sheet.locator("input[type=date]").fill("2027-01-01")
    page.screenshot(path=str(OUT / f"upload_{role}_{width}_2.png"))
    sheet.get_by_role("button", name="올리기", exact=True).click()
    expect(page.get_by_text("서류를 읽지 못했어요", exact=False).first).to_be_visible()
    page.wait_for_timeout(300)
    page.screenshot(path=str(OUT / f"upload_{role}_{width}_3.png"))
    body, = sent
    start = body.index(b"\xff\xd8\xff")
    image = Image.open(BytesIO(body[start:]))
    print("[TEST]", role, width, image.size, len(body))
    assert image.format == "JPEG" and max(image.size) == 2400 and len(body) < 2 * 1024 * 1024 + 4096
