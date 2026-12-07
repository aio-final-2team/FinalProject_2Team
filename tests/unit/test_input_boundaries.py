"""[TEST] 특정 QA 문장 대신 문자열·현재 시각의 경계를 검사해요."""
from datetime import datetime, time, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.api.schemas.actions import ChildMemoIn, MessageIn, NotePatchIn
from app.api.schemas.onboarding import ChildPatch
from app.api.schemas.meetups import MeetupIn
from app.api.schemas.requests import RequestCreateIn
from app.core.note_activities import ActivitySuggestIn
from app.core import meetups
from app.core.schedule import KST


def test_required_text_and_nested_strings_share_input_boundary():
    for model, body in [(ChildMemoIn, {"child_id": uuid4(), "memo": " \t\n\u3000"}),
                        (MessageIn, {"body": " \n\t"}),
                        (RequestCreateIn, {"client_request_id": "[TEST] key", "child_id": uuid4(),
                                           "type": "inquiry", "body": " \u3000"}),
                        (ChildPatch, {"display_name": "[TEST] 이\x00름"}),
                        (ActivitySuggestIn, {"note_date": datetime.now(KST).date(), "photo_ids": [uuid4()],
                                            "teacher_text": "[TEST] 활동\x00"}),
                        (NotePatchIn, {"content": {"items": [{"key": "day", "label": "[TEST] 줄", "value": "[TEST] 글",
                                                             "source": {"type": "document", "document_id": uuid4(),
                                                                        "document_title": "[TEST] 자료\x00"}}]}})]:
        with pytest.raises(ValidationError):
            model.model_validate(body)
    value = "  [TEST] 한글🙂\n글  "
    assert MessageIn(body=value).body == value


@pytest.mark.parametrize("now", [datetime(2032, 5, 3, 19, 40, tzinfo=KST),
                                 datetime(2032, 5, 8, 16, 0, tzinfo=KST)])
def test_meetup_candidates_use_one_creation_time(monkeypatch, now):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now
    monkeypatch.setattr(meetups, "datetime", Clock)
    body = MeetupIn(title="[TEST] 모임", place="[TEST] 공원", date_from=now.date()-timedelta(days=1),
                    date_to=now.date(), duration_minutes=30,
                    preference="weekend_day" if now.weekday() >= 5 else "weekday_evening")
    slots = meetups.candidates(body, [time(19)], [])
    assert slots and all(s["start_at"] > now for s in slots)
    body.date_to = body.date_from
    assert meetups.candidates(body, [time(19)], []) == []
