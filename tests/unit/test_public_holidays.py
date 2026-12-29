"""[TEST] 저장소 달력과 서버 추가 휴일이 모든 날짜 계산에 이어져요."""

import json
import logging
from datetime import date, datetime
from pathlib import Path

import pytest

from app.core import config, schedule
from app.modules.documents import day_sources, event_review

TABLE = Path(__file__).resolve().parents[2] / "data/external/public_holidays.json"


def test_table_and_server_additions_are_a_sorted_union(monkeypatch):
    monkeypatch.setenv("HOLIDAYS", "2026-12-25, 2027-01-01,2027-01-04,2027-01-04")
    expected = {date.fromisoformat(day) for day in json.loads(TABLE.read_text())["days"]} | {date(2027, 1, 4)}
    assert config.load_settings().holidays == tuple(sorted(expected))
    monkeypatch.setenv("HOLIDAYS", "")
    assert set(config.load_settings().holidays) == expected - {date(2027, 1, 4)}


def test_normal_deadline_and_notifications_skip_lunar_new_year(monkeypatch):
    monkeypatch.delenv("HOLIDAYS", raising=False)
    monkeypatch.setattr(schedule, "settings", config.load_settings())
    start = datetime(2026, 2, 13, 18, tzinfo=schedule.KST)
    assert schedule.due_at(start, "complaint", "normal") == datetime(2026, 2, 19, 18, tzinfo=schedule.KST)
    assert schedule.deliver_after(start, "teacher") == datetime(2026, 2, 19, 9, tzinfo=schedule.KST)
    assert schedule.due_at(start, "complaint", "urgent") == start.replace(hour=20)


@pytest.mark.parametrize("today,missing", [
    ("2027-10-31", []), ("2027-11-01", [2028]), ("2028-01-01", [2028]),
    ("2028-11-01", [2028, 2029]), ("2024-10-01", [2024]),
    ("2026-11-01", []),
])
def test_missing_year_warns_once_without_blocking_settings(monkeypatch, caplog, today, missing):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(today + "T12:00:00").replace(tzinfo=tz)
    monkeypatch.setattr(config, "datetime", Clock, raising=False)
    with caplog.at_level(logging.WARNING, logger=config.__name__):
        loaded = config.load_settings()
    warnings = [r.message for r in caplog.records if r.name == config.__name__]
    assert len(warnings) == bool(missing)
    assert all(str(year) in warnings[0] for year in missing)
    assert loaded.jwt_secret


@pytest.mark.parametrize("first,last,ask", [
    ("2027-03-01", None, False),  # 삼일절(월)
    ("2027-02-06", "2027-02-09", False),  # 주말 + 설날 + 대체공휴일
    ("2027-02-06", "2027-02-10", True),  # 수요일은 평일
    ("2027-02-13", "2027-02-14", False),  # 주말뿐
    ("2027-03-02", None, True),
])
def test_director_only_confirms_closure_with_an_open_day(monkeypatch, first, last, ask):
    first, last = date.fromisoformat(first), date.fromisoformat(last) if last else None
    monkeypatch.delenv("HOLIDAYS", raising=False)
    monkeypatch.setattr(schedule, "settings", config.load_settings())
    row = dict(document_id="doc", document_title="[TEST] 안내", classroom_ids=[], date=first, end_date=last,
               title="[TEST] 이름과 무관한 쉬는 날", closed=True, status="pending", conflict=False, before=None,
               missing=False)
    monkeypatch.setattr(event_review.calendar, "events", lambda *_: [row])
    monkeypatch.setattr(event_review.calendar, "closed_spans", lambda *_: [])
    monkeypatch.setattr(event_review.compare_review, "unsettled", lambda *_: [])
    monkeypatch.setattr(event_review.compare_jobs, "state", lambda *_: "done")
    monkeypatch.setattr(event_review, "_lines", lambda *_: [row])
    assert bool(event_review.tasks(None, "org")) is ask


def test_pending_march_first_closure_is_already_known_from_calendar(monkeypatch):
    monkeypatch.delenv("HOLIDAYS", raising=False)
    monkeypatch.setattr(schedule, "settings", config.load_settings())
    row = dict(title="[TEST] 삼일절 휴원", date=date(2027, 3, 1), end_date=None, closed=True,
               status="pending", evidence={})
    assert "원이 쉬는 날" in day_sources._event_fact([row], False)


def test_history_seed_skips_same_public_and_extra_days(monkeypatch):
    from db.seeds import history
    monkeypatch.delenv("HOLIDAYS", raising=False)
    monkeypatch.setattr(schedule, "settings", config.load_settings())
    assert history.school_days(date(2026, 2, 13), 2, 1) == [date(2026, 2, 19), date(2026, 2, 20)]
    monkeypatch.setenv("HOLIDAYS", "2026-02-19")
    monkeypatch.setattr(schedule, "settings", config.load_settings())
    assert history.school_days(date(2026, 2, 13), 1, 1) == [date(2026, 2, 20)]
