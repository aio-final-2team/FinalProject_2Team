"""[TEST] 띄어쓰기 없는 긴 글을 보내도 화면이 옆으로 밀리지 않아요(폭 390). 밀리면 아래 메뉴와 입력칸이 화면 밖으로 나가요."""

import pytest

from tests.integration.api.helpers import BASE
from tests.integration.api.test_buddy_after_send import URL, ask, card, send
from tests.integration.api.test_buddy_ask import planner as planner, say
from tests.integration.api.test_cards import create
from tests.integration.api.test_day_note_screens import day as day
from tests.integration.api.test_escalation_note import escalate
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web
from tests.integration.api.test_parent_tour import tour as tour

LONG = ("하늘이가어제부터기침을조금씩해서병원에다녀왔는데괜찮은지궁금해요" * 5)[:120]
# 화면 폭과, 긴 글이 든 칸이 화면 밖으로 나갔는지 함께 봐요. 말줄임(…)으로 자른 한 줄은 빼요
OUT = """(head) => {
  const cut = (e) => { for (let i = 0; e && i < 4; i++, e = e.parentElement) { const s = getComputedStyle(e); if (s.textOverflow === 'ellipsis' || s.webkitLineClamp !== 'none') return true; } return false; };
  const seen = [...document.querySelectorAll('#root *')].filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.data.includes(head)));
  const out = seen.filter((e) => { const b = e.getBoundingClientRect(); return b.width && !cut(e) && (b.left < -1 || b.right > innerWidth + 1); });
  return { seen: seen.length, wide: document.documentElement.scrollWidth - innerWidth, out: out.map((e) => e.outerHTML.slice(0, 160)) };
}"""


def fits(page, where):
    page.wait_for_function("(head) => document.querySelector('#root').innerText.includes(head)", arg=LONG[:12])
    page.wait_for_timeout(400)
    got = page.evaluate(OUT, LONG[:12])
    assert got["seen"] and got["wide"] <= 0 and not got["out"], (where, got)


@pytest.mark.parametrize("kind", ["inquiry", "medication"])
def test_parent_screens_do_not_slide_sideways(tour, planner, client, parent, kind):
    page, _ = tour
    page.set_viewport_size({"width": 390, "height": 844})
    planner.plans["기침을조금씩해서"] = ask(kind, **({"care": {"medication_name": LONG[:60], "medication_time": LONG[:60]}} if kind == "medication" else {}))
    page.goto(URL)
    say(page, LONG)
    card(page).wait_for()
    fits(page, "확인 카드")
    send(page)
    page.get_by_text("선생님께 전했어요").first.wait_for()
    fits(page, "보낸 뒤")
    rid = max((r for r in client.get(f"{BASE}/requests", headers=parent).json()["items"] if r["type"] == kind), key=lambda r: r["created_at"])["id"]
    assert client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": LONG}).status_code == 201
    # 투약은 목록에 글 대신 "투약 요청"이라고만 나와서 상세만 봐요
    for path in (f"/parent/requests/{rid}", *(["/parent/requests"] if kind == "inquiry" else [])):
        page.goto("http://localhost" + path)
        fits(page, path)


@pytest.mark.parametrize("entry", ["thread", "list"])
@pytest.mark.parametrize("width", [390, 1280])
def test_staff_screens_do_not_slide_sideways(day, client, parent, teacher, entry, width):
    page, open_page, _ = day
    page.set_viewport_size({"width": width, "height": 844})
    rid, cid = create(client, parent, teacher, type="inquiry", body=LONG)
    open_page("teacher", "/teacher/inbox" if entry == "list" else f"/teacher/inbox/{cid}")
    if entry == "list":
        page.locator(f'a[href="/teacher/inbox/{cid}"]').first.click()
        page.wait_for_url(f"**/teacher/inbox/{cid}")
    fits(page, "담임 카드")
    page.goto("http://localhost/teacher/inbox")
    fits(page, "담임 받은함")
    assert client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": LONG}).status_code == 201
    if entry == "list":
        page.locator(f'a[href="/teacher/inbox/{cid}"]').first.click()
        page.wait_for_url(f"**/teacher/inbox/{cid}")
    else:
        page.goto(f"http://localhost/teacher/inbox/{cid}")
    fits(page, "주고받은 글")
    report = escalate(client, teacher, cid, LONG)
    open_page("director", f"/director/inbox/{report}")
    fits(page, "원장 보고")
