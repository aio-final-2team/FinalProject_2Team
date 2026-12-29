"""[TEST] 직접 쓴 제목·사유와 미상인 옛 기억은 글이 같아도 보존한다."""

from pathlib import Path

import pytest

from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("path", ["/teacher/memory", "/teacher/old/memory", "/director/memory"])
def test_written_and_legacy_text_survive_and_generated_reason_folds(web, width, path):
    page, open_page, writes, _ = web
    page.set_viewport_size(dict(width=width, height=900))
    def row(number, content, **extra):
        return dict(id=number, kind="rejection_reason", title="거절 이유", content=content, reason_code="policy",
                    structured={}, created_at="2026-12-29T09:00:00+09:00", source="memory", **extra)
    items = [row(1, "거절 이유: policy"), row(2, "거절 이유: policy"), row(3, "[TEST] 서버가 대신 쓴 사유")]
    items[0]["structured"] = {"reason_generated": False}
    items[2]["structured"] = {"reason_generated": True}
    items += [{**row(4, "[TEST] 규칙 본문"), "kind": "rule", "title": "개별 답변 규칙"},
              {**row(5, "[TEST] 자동 제목의 내용"), "kind": "rule", "title": "상담·답변 규칙", "title_generated": True}]
    page.route("**/api/v1/memories*", lambda r: r.fulfill(json={"items": items, "total": len(items)}))
    open_page(path.split("/")[1], path)
    page.get_by_text("[TEST] 규칙 본문", exact=True).first.wait_for()
    if path == "/teacher/memory":  # 거절한 이유는 바로 쓰지 않아 접혀 있어요
        page.get_by_role("button", name="아직 쓰지 않는 기억 3개 보기").click()
    shots = Path("Docs/QA/assets/화면/2026-12-29_E3")
    shots.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(shots / f"W30-{path.replace('/', '-')}-{width}.png"), full_page=True)
    assert page.get_by_text("거절 이유: policy", exact=True).count() == 2
    assert not page.get_by_text("[TEST] 서버가 대신 쓴 사유", exact=True).count()
    if path != "/teacher/memory":
        assert page.get_by_text("개별 답변 규칙", exact=True).count() == 1
        assert not page.get_by_text("상담·답변 규칙", exact=True).count()
    if path == "/teacher/memory":
        page.route("**/api/v1/memories/1", lambda r: r.fulfill(status=204))
        with page.expect_request("**/api/v1/memories/1") as deletion:
            page.get_by_role("region", name="아직 쓰지 않는 기억").get_by_role("button", name="지우기", exact=True).first.click()
        assert deletion.value.method == "DELETE"
    else:
        page.get_by_role("button", name="이 기억 지우기", exact=True).first.click()
        page.get_by_role("button", name="취소", exact=True).click()
    assert not writes
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
