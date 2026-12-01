"""실제 평가 요청은 외부 호출 전에 예산을 예약해야 한다."""

import pytest

from tools.eval_daily_note import CallLimitReached as DailyCallLimitReached
from tools.eval_daily_note import Usage
from tools.eval_risk_stages import CallLimitReached as RiskCallLimitReached
from tools.eval_risk_stages import CallMeter


def test_daily_note_usage_stops_before_call_over_budget():
    meter = Usage(max_calls=2)
    meter.reserve()
    meter.reserve()
    with pytest.raises(DailyCallLimitReached):
        meter.reserve()
    assert meter.summary()["calls"] == 2


def test_risk_meter_stops_before_call_over_budget():
    meter = CallMeter(limit=2)
    meter.reserve()
    meter.reserve()
    with pytest.raises(RiskCallLimitReached):
        meter.reserve()
    assert meter.summary()["calls_started"] == 2
