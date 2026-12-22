"""[TEST] 활동 사진과 모임 일정은 기존 권한과 순서를 지킨다."""

from datetime import datetime, timedelta
from unittest.mock import Mock

from app.api.schemas.meetups import MeetupIn
from app.core import note_activities, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import notes
from app.modules.documents import calendar
from app.modules.meetups import meetups
from app.modules.photos import class_photos
from tests.integration.db.test_pr2fix_b import DAY, analyze, design, revoke, teacher as teacher, upload


def test_activity_photos_keep_selection_order_and_check_consent(teacher, monkeypatch):
    ids = [upload(teacher), upload(teacher)]
    for key in ids:
        for face in analyze(monkeypatch, teacher, key, seed.CHILD):
            class_photos.assign(teacher, key, face["id"], seed.CHILD)
    body = note_activities.ActivitySuggestIn(note_date=DAY, photo_ids=ids[::-1])
    monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "mock")
    suggest = Mock(wraps=note_activities.suggest)
    monkeypatch.setattr(note_activities, "suggest", suggest)
    result = notes.suggest_activities(teacher, seed.CLASS_STAR, body)
    photos = suggest.call_args.args[1]
    assert [p["id"] for p in photos] == body.photo_ids
    assert all(p["storage_path"] for p in photos)
    assert result.activities[0].cover_photo_id == body.photo_ids[0]

    design(monkeypatch, "a")
    assert notes.suggest_activities(teacher, seed.CLASS_STAR, body).activities
    assert [p["id"] for p in suggest.call_args.args[1]] == body.photo_ids
    revoke(seed.PARENT, "ai_processing")
    for name in ("legacy", "a"):
        design(monkeypatch, name)
        result = notes.suggest_activities(teacher, seed.CLASS_STAR, body)
        assert result.activities == [] and result.skipped_photo_count == 2
        assert {p.photo_id for p in result.skipped_photos} == set(body.photo_ids)
    assert suggest.call_count == 4


def test_meetup_avoids_visible_calendar_range(seeded_db, monkeypatch):
    parent = users.get_user(seed.PARENT)
    today = datetime.now(KST).date()
    saturday = today + timedelta(days=12 - today.weekday())
    end = saturday + timedelta(days=7)
    body = MeetupIn(title="[TEST] 모임", place="[TEST] 공원", date_from=saturday, date_to=end,
                    preference="weekend_day", duration_minutes=60)
    listing = Mock(return_value={"items": [{"date": saturday, "end_date": saturday + timedelta(days=1)}]})
    monkeypatch.setattr(calendar, "listing", listing)
    result = meetups.create(parent, seed.CLASS_STAR, body)
    listing.assert_called_once_with(parent, saturday, end)
    assert [slot["start_at"].astimezone(KST).date() for slot in result["slots"]] == [end] * 3
