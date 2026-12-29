"""[TEST] pytest 플러그인: 화면 시험 결과와 390px 사진을 남긴다. 판정은 시험의 assert 그대로다."""
import json
from pathlib import Path

import pytest

TARGETS = ("test_typed_chip_label_", "test_clicked_reply_chip_")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if report.when != "call":
        return
    root = Path(item.config.rootpath)
    folder = root / "data/evaluation/결정_근거/2026-12-29/추천_단추와_직접_입력"
    path = folder / "raw-results.json"
    rows = json.loads(path.read_text()) if path.exists() else []
    rows.append({"test": item.nodeid, "outcome": report.outcome})
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    if item.name.startswith(TARGETS) and "tour" in item.funcargs:
        page, _ = item.funcargs["tour"]
        if page.viewport_size["width"] == 390:
            shots = root / "Docs/QA/assets/화면/2026-12-29_E2"
            shots.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(shots / f"{item.originalname}-390.png"), full_page=True)
