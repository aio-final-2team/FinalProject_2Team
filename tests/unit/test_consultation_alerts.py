"""지연 신호·자원·기관·시각 경계의 판정을 확인해요."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.core.consultation_alerts import DELAYED, ENDING, EXTENDED, alerts, message
from app.modules.orchestration.staff_instructions import _verified
from tests.integration.api.test_consultation_reminders import NOW


@pytest.mark.parametrize("change,expected", [({}, True), ({"teacher_id": "other"}, True),
                                            ({"room_id": "other"}, True),
                                            ({"room_id": "other", "teacher_id": "other"}, False),
                                            ({"mode": "video"}, True),
                                            ({"mode": "video", "teacher_id": "other"}, False),
                                            ({"org_id": "other"}, False),
                                            ({"status": "done"}, False), ({"status": "cancelled"}, False),
                                            ({"expected_end_at": None}, False),
                                            ({"expected_end_at": NOW+timedelta(minutes=10)}, False)])
def test_delay_requires_explicit_signal_and_shared_resource_in_same_org(change, expected):
    prior = {"id": "prior", "org_id": "org", "teacher_id": "teacher", "room_id": "room",
             "start": NOW-timedelta(minutes=20), "scheduled_end": NOW+timedelta(minutes=10),
             "end": NOW+timedelta(minutes=35), "expected_end_at": NOW+timedelta(minutes=35), "status": "confirmed",
             "mode": "in_person"}
    target = {**prior, "id": "target", "start": NOW+timedelta(minutes=10), "end": NOW+timedelta(minutes=40),
              "scheduled_end": NOW+timedelta(minutes=40), "expected_end_at": None}
    result = list(alerts([{**prior, **change}, target], NOW))
    assert any(b["id"] == "target" and kind == DELAYED for b, kind, until in result) == expected


def test_consultation_texts_write_dates_like_the_other_screens():
    booking = {"start": NOW, "end": NOW+timedelta(minutes=30)}  # 11월 16일 월요일 09:20~09:50
    slot = {"start": NOW+timedelta(days=1), "end": NOW+timedelta(days=1, minutes=30), "room": "상담실", "room_id": "r1"}
    card = SimpleNamespace(kind="consult_slots", payload={"slots": [slot]})
    _verified(None, None, SimpleNamespace(cards=[card]))
    assert card.payload["text"] == "11월 17일 (화) 09:20 상담실"
    assert "11월 16일 (월) 09:50쯤" in message(booking, EXTENDED, [])
    assert "11월 16일 (월) 09:50까지" in message(booking, ENDING, [])
    assert "11월 17일 (화) 09:20~09:50" in message(booking, DELAYED, [slot])
