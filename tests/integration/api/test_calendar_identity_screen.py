"""[TEST] 일정 제목 대신 서버 번호로만 비교 카드·홈 건수를 묶는다."""

import os
from pathlib import Path
from uuid import UUID

import pytest

from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

PATHS = ["/teacher/calendar?date=2026-12-29", "/teacher/calendar", "/teacher/home"]


def uid(n):
    return str(UUID(int=n))


def row(n, title, day="2026-12-29", **identity):
    source = dict(document_id=uid(n), document_title=f"[TEST] {n}반 행사 안내", location="본문")
    return dict(**source, title=title, date=day, end_date=None, sources=[source], conflict=True,
                conflict_dates=["2026-12-29", "2026-12-30"], confirmed=False, event_id=None,
                closed=False, **identity)


def check(web, width, path, case, items, groups):
    from playwright.sync_api import expect

    page, open_page, writes, _ = web
    page.set_viewport_size(dict(width=width, height=900))
    page.route("**/api/v1/calendar?*", lambda r: r.fulfill(json={"items": items, "closed_days": []}))
    # 홈의 나머지 일은 비워 일정 건수만 확인한다. 실제 AI·외부 서비스는 부르지 않는다.
    page.route("**/api/v1/**/class-photos?*", lambda r: r.fulfill(json={"items": [], "review": []}))
    open_page("teacher", path)
    if path == "/teacher/home":
        part = page.locator('a.arow[href^="/teacher/calendar"]')
        expect(part).to_have_count(1)
    else:
        part = page.get_by_role("article")
        expect(part.first).to_be_visible()
    shots = Path(os.environ.get("W13_SHOTS", "var/test-artifacts/calendar-identity"))
    shots.mkdir(parents=True, exist_ok=True)
    name = "home" if path.endswith("home") else "calendar-date" if "?date=" in path else "calendar"
    page.screenshot(path=str(shots / f"{case}-{name}-{width}.png"), full_page=True)
    if path == "/teacher/home":
        expect(part.locator(".acount")).to_have_attribute("aria-label", f"{len(groups)}건")
        assert part.get_attribute("href") == ("/teacher/calendar?date=2026-12-29" if len(groups) == 1 else "/teacher/calendar")
    else:
        expect(part).to_have_count(len(groups))
        actual = [sorted(card.locator("a").all_text_contents()) for card in part.all()]
        expected = [sorted(item["document_title"] for item in group) for group in groups]
        assert sorted(actual) == sorted(expected), "[TEST] 다른 행사 자료가 섞이거나 같은 행사 자료가 빠짐"
        actual_links = [sorted(card.locator("a").evaluate_all("links => links.map(a => a.getAttribute('href'))")) for card in part.all()]
        expected_links = [sorted(f"/teacher/class/{item['document_id']}" for item in group) for group in groups]
        assert sorted(actual_links) == sorted(expected_links), "[TEST] 각 행사 원문 주소를 그대로 열어야 해요"
        for card in part.all():
            assert card.locator("dt").count() == 2
    assert not writes
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("path", PATHS)
def test_same_title_keeps_different_events_apart(web, width, path):
    # 같은 제목인 두 반 + 공백만 다른 한 반. 날짜 목록도 같지만 번호가 다르다.
    groups = [[row(n, title, conflict_group_id=uid(100 + g), candidate_id=uid(200 + n))
               for n in (g * 2 + 1, g * 2 + 2)]
              for g, title in enumerate(["졸업 여행", "졸업 여행", "졸업여행"])]
    for group in groups:
        group[1]["date"] = "2026-12-30"
    check(web, width, path, "same-title", sum(groups, []), groups)


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("path", PATHS)
def test_different_titles_share_only_server_identity(web, width, path):
    groups = []
    for g, field in enumerate(["conflict_group_id", "event_id", "candidate_id"]):
        group = [row(10 + g * 2 + n, title, day, **({field: uid(400 + g)} if field != "event_id" else {}))
                 for n, (title, day) in enumerate([(f"[TEST] {g}반 수료식", "2026-12-29"),
                                                  (f"[TEST] {g}반 졸업 행사", "2026-12-30")])]
        if field == "event_id":
            for item in group:
                item[field] = uid(400 + g)
        if field == "conflict_group_id":
            for n, item in enumerate(group):
                item.update(event_id=uid(500 + n), candidate_id=uid(600 + n))
        groups.append(group)
    check(web, width, path, "different-title", sum(groups, []), groups)


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("path", PATHS)
def test_legacy_events_without_identity_stay_separate(web, width, path):
    items = [row(30, "[TEST] 옛 졸업 여행"), row(31, "[TEST] 옛 졸업 여행", "2026-12-30")]
    check(web, width, path, "legacy", items, [[item] for item in items])
