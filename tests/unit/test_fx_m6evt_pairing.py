"""[TEST] 멀리 떨어진 날짜도 대조하되 반복 행사 중 대응하는 날짜만 묶는다."""
from uuid import uuid4

from app.modules.consultations.event_checks import compare_calendar
from app.modules.documents.ingest import event_calendar
from tests.unit.test_fx_m6evt_calendar import TODAY, row


def test_distant_partial_notice_keeps_the_nearest_occurrence_key():
    schedule, notice = uuid4(), uuid4()
    sources = [row(schedule, "- 겨울공연: 2026-12-01\n- 겨울공연: 2026-12-10", kind="schedule"),
               row(notice, "- 겨울공연: 2027-01-25", key=2)]
    partial = event_calendar(sources, notice, TODAY)
    full = event_calendar(sources, schedule, TODAY)
    assert list(partial) == ["겨울공연 · 2회"]
    assert partial["겨울공연 · 2회"] == full["겨울공연 · 2회"]
    first = compare_calendar(full["겨울공연 · 1회"], "겨울공연 · 1회", TODAY)
    second = compare_calendar(partial["겨울공연 · 2회"], "겨울공연 · 2회", TODAY)
    assert not first["conflicts"] and {f["date"] for f in first["facts"]} == {"2026-12-01"}
    assert {f["date"] for f in second["facts"]} == {"2026-12-10", "2027-01-25"}
    assert len(second["conflicts"]) == 1 and second["conflicts"][0]["kind"] == "date"
