"""[TEST] 기록 전용 표지는 한 곳에서 정의하고 사람이 보는 조회가 같은 조건을 쓴다."""

from pathlib import Path

from app.core.log_policy import RECORD_ONLY, visible_events

ROOT = Path(__file__).resolve().parents[2] / "apps/api/app"


def test_marker_and_filter_share_one_key():
    assert RECORD_ONLY == {"record_only": True}
    assert "'record_only'" in visible_events() and visible_events("e").startswith("(e.detail")


def test_human_facing_event_reads_use_the_filter():
    for path in ("modules/cards/card_views.py", "modules/requests/care.py", "modules/requests/ports.py"):
        assert "visible_events(" in (ROOT / path).read_text(), path
