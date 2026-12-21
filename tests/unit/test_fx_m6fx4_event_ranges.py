"""[TEST] 기간의 양끝은 같은 회차에서 대조하고 반복 일정과 섞지 않는다."""
from uuid import uuid4

import pytest

from app.modules.consultations.event_checks import compare_calendar
from app.modules.documents.ingest import event_calendar
from tests.unit.test_fx_m6evt_calendar import TODAY, row


@pytest.mark.parametrize("old,new", [
    ("2026-12-23~2026-12-24", "2026-12-23~2026-12-25"),
    ("12/23~24", "12/23~25"),
    ("2026년 12월 23일~24일", "2026년 12월 23일~25일"),
    ("2026-12-23~2026-12-24", "2026-12-23~2027-01-25"),
])
def test_range_endpoints_are_compared_in_one_occurrence(old, new):
    source = uuid4()
    sources = [row(uuid4(), f"- 겨울캠프: {old}", kind="schedule"),
               row(source, f"- 겨울캠프: {new}", key=2)]
    events = event_calendar(sources, source, TODAY)
    assert list(events) == ["겨울캠프"]
    data = compare_calendar(events["겨울캠프"], "겨울캠프", TODAY)
    assert any(c["kind"] == "date" for c in data["conflicts"]), "[TEST] 기간의 끝날짜 충돌이 빠졌어요"
    assert len({f["date"] for f in data["facts"]}) == 3


def test_matching_ranges_and_point_notice_do_not_conflict():
    source = uuid4()
    sources = [row(source, "- 겨울캠프: 2026-12-23(수)~2026-12-24(목)", kind="schedule"),
               row(uuid4(), "- 겨울캠프: 2026-12-23~2026-12-24", key=2),
               row(uuid4(), "- 겨울캠프: 2026-12-23", key=3)]
    events = event_calendar(sources, source, TODAY)
    assert list(events) == ["겨울캠프"]
    data = compare_calendar(events["겨울캠프"], "겨울캠프", TODAY)
    assert not data["conflicts"]
    assert {f["date"] for f in data["facts"]} == {"2026-12-23", "2026-12-24"}


def test_repeated_ranges_keep_their_own_endpoints():
    schedule, source = uuid4(), uuid4()
    sources = [row(schedule, "- 겨울캠프: 2026-12-21~2026-12-22\n- 겨울캠프: 2026-12-28~2026-12-29",
                   kind="schedule"), row(source, "- 겨울캠프: 2026-12-28~2026-12-30", key=2)]
    events = event_calendar(sources, source, TODAY)
    assert list(events) == ["겨울캠프 · 2회"]
    data = compare_calendar(events["겨울캠프 · 2회"], "겨울캠프 · 2회", TODAY)
    assert {f["date"] for f in data["facts"]} == {"2026-12-28", "2026-12-29", "2026-12-30"}
    assert [c["kind"] for c in data["conflicts"]] == ["date"]
