"""[TEST] 상담 희망의 첫 읽기·변경·재확인 호출 예산을 실제 판정 함수로 확인해요."""

import json
from datetime import datetime
from unittest.mock import Mock

import pytest

from app.core.schedule import KST
from app.modules.consultations import slots

NOW = datetime(2026, 12, 31, 10, tzinfo=KST)
PRIOR = dict(date_from="2027-01-05", date_to="2027-01-05", before="16:00")


def test_first_wish_uses_flat_answer_without_previous():
    model = Mock()
    model.json.return_value = dict(weekdays=[1], after="14:00", before="14:30")
    found = slots.read_preference("[TEST] 화요일 오후 2시", NOW, model=model)
    assert found == model.json.return_value
    assert model.json.call_count == 1
    sent = json.loads(model.json.call_args.args[1])
    assert "text" in sent and not {"body", "open_text", "previous"} & sent.keys()


@pytest.mark.parametrize("previous", [None, PRIOR])
def test_general_model_failure_stops_after_one_call_without_restoring_fallback(previous):
    model = Mock()
    model.json.side_effect = TimeoutError("[TEST] unavailable")
    assert slots.read_preference("[TEST] 화요일 오후 2시", NOW, model=model,
                                 previous=previous, fallback=PRIOR) == {"invalid_date": True}
    assert model.json.call_count == 1


@pytest.mark.parametrize("previous,first,expected", [
    (None, {"weekdays": [1]}, {"weekdays": [1]}),
    (PRIOR, {"revision": "change", "wishes": [
        {"calendar": {"from": 0}, "time": {"part_of_day": "pm"}}]},
     dict(date_from="2027-01-05", date_to="2027-01-05", part_of_day="pm", _complete=True)),
    (None, {"date_from": "2027-01-05", "date_to": "2027-01-05", "weekdays": [3]},
     {"invalid_date": True}),
])
def test_only_specific_validation_rechecks_once_then_keeps_first_result(previous, first, expected):
    model = Mock()
    model.json.side_effect = [first, TimeoutError("[TEST] unavailable on recheck")]
    found = slots.read_preference("[TEST] 화요일 오후 2시", NOW, model=model, previous=previous)
    assert found == expected
    assert model.json.call_count == 2
