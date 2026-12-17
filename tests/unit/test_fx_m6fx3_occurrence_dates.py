"""[TEST] 날짜 오류는 같은 이름의 정상 회차 근거에 섞이지 않는다."""
from uuid import uuid4

import pytest

from app.modules.consultations.event_checks import compare_calendar
from app.modules.documents.ingest import event_calendar
from tests.unit.test_fx_m6evt_calendar import TODAY, row


@pytest.mark.parametrize("invalid", ["2026-12-32(목)", "12/32(목)"])
def test_invalid_date_contaminates_valid_occurrence(invalid):
    source = uuid4()
    sources = [row(source, f"- 숲체험: 2026-12-23(수)\n- 숲체험: {invalid}")]
    events = event_calendar(sources, source, TODAY)
    valid = compare_calendar(events["숲체험 · 1회"], "숲체험 · 1회", TODAY)
    assert [f["date"] for f in valid["facts"]] == ["2026-12-23"]
    assert valid["conflicts"] == [], "[TEST] 정상 회차에 날짜 오류가 섞였어요"
    broken = compare_calendar(events["숲체험 · 2회"], "숲체험 · 2회", TODAY)
    assert broken["facts"] == []
    assert [c["kind"] for c in broken["conflicts"]] == ["invalid_date"]


def test_another_document_invalid_date_does_not_hold_a_dated_occurrence():
    source = uuid4()
    sources = [row(source, "- 숲체험: 2026-12-23(수)"),
               row(uuid4(), "- 숲체험: 2026-12-32(목)", key=2)]
    events = event_calendar(sources, source, TODAY)
    valid = compare_calendar(events["숲체험"], "숲체험", TODAY)
    assert [f["date"] for f in valid["facts"]] == ["2026-12-23"]
    assert valid["conflicts"] == []
