"""[TEST] 행사 단위 추출은 날짜 없는 목록도 보존하고 원문을 수정하지 않는다."""
from datetime import date
from uuid import uuid4

from app.modules.consultations.event_checks import compare_dates
from app.modules.documents.ingest import event_calendar
from app.modules.documents.parsing import NO_HEADING_LOCATION

TODAY = date(2026, 12, 17)


def row(doc, content, *, kind="notice", location=NO_HEADING_LOCATION, key=1):
    return dict(document_id=doc, chunk_id=key, source=kind, document_title="[TEST] 행사",
                effective_from=TODAY, location=location, content=content)


def test_undated_bullet_events_keep_their_names():
    doc = uuid4()
    sources = [row(doc, "- 겨울축제: 미정\n- 봄축제: 조율 중")]
    assert event_calendar(sources, doc, TODAY) == {"겨울축제": [], "봄축제": []}


def test_other_document_does_not_supply_a_missing_source_date():
    doc = uuid4()
    sources = [row(doc, "- 겨울축제: 미정"), row(uuid4(), "- 겨울축제: 2026-12-23", kind="schedule", key=2)]
    assert event_calendar(sources, doc, TODAY) == {"겨울축제": []}


def test_invalid_date_stays_visible_and_year_is_inferred():
    doc = uuid4()
    original = "- 겨울축제: 12/32(화)\n- 봄축제: 1/4(월)"
    sources = [row(doc, original)]
    events = event_calendar(sources, doc, TODAY)
    invalid = compare_dates(events["겨울축제"], "겨울축제", TODAY)
    assert invalid["conflicts"][0]["kind"] == "invalid_date"
    assert invalid["conflicts"][0]["id"] == 1
    valid = compare_dates(events["봄축제"], "봄축제", TODAY)
    assert valid["facts"][0]["date"] == "2027-01-04" and not valid["conflicts"]
    assert sources[0]["content"] == original


def test_partial_notice_reuses_the_calendar_occurrence_key():
    schedule, notice = uuid4(), uuid4()
    sources = [row(schedule, "- 겨울공연: 2026-12-21\n- 겨울공연: 2026-12-24", kind="schedule"),
               row(notice, "- 겨울공연: 2026-12-24", key=2)]
    full = event_calendar(sources, schedule, TODAY)
    partial = event_calendar(sources, notice, TODAY)
    assert list(full) == ["겨울공연 · 1회", "겨울공연 · 2회"]
    assert list(partial) == ["겨울공연 · 2회"]


def test_dated_and_undated_events_in_one_section_stay_separate():
    doc = uuid4()
    source = row(doc, "- 12/21(월) 겨울공연 연습을 합니다.\n- 겨울공연 본공연 날짜는 미정입니다.", location="겨울공연")
    events = event_calendar([source], doc, TODAY)
    assert list(events) == ["겨울공연 · 1회", "겨울공연 · 2회"]
    assert events["겨울공연 · 1회"] and not events["겨울공연 · 2회"]
