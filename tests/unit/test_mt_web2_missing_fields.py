"""[TEST] 반 공통 활동과 아이별 마감 자료를 한 아이씩 H5와 같은 규칙으로 판정한다."""

import pytest


@pytest.mark.parametrize("care,expected", [
    ({"cancelled_by_parent": True, "rejection": None}, ["care"]),
    ({"cancelled_by_parent": False, "rejection": {"reason_text": "[TEST] 거절"}}, ["care"]),
    ({"cancelled_by_parent": False, "rejection": None}, []),
])
def test_care_and_confirmed_activity(care, expected):
    from app.modules.daily_notes.missing_fields import note_fields

    request = {"type": "pickup", "care": care}
    child = {"memo": "[TEST] 관찰", "requests": [request]}
    entry = {"activities": "[TEST] 이전 입력", "activity_items": [{"confirmed": False, "text": "[TEST] 후보"}]}
    assert note_fields(entry, child, True) == ["activity", *expected]
    entry["activity_items"][0]["confirmed"] = True
    fields = note_fields(entry, child, True)
    assert fields == expected
    assert "[TEST]" not in str(fields)


def test_missing_by_child_does_not_change_h5():
    from app.modules.daily_notes.care_service import close_inputs
    from app.modules.daily_notes.missing_fields import note_fields

    first = {"memo": "[TEST] 블록", "requests": []}
    second = {"memo": "  ", "requests": [{"type": "inquiry"}]}
    entry = {"activities": " ", "children": [first, second]}
    assert close_inputs(entry) == (False, True, False)
    assert note_fields(entry, first, True) == ["activity", "care"]
    assert note_fields(entry, second, False) == ["activity", "observation", "care", "photo"]
    assert close_inputs(entry) == (False, True, False)


@pytest.mark.parametrize("summaries,observations,expected", [
    ([" ", None], [], ["previous_record", "observation"]),
    (["[TEST] 기록"], [" "], ["observation"]),
    (["[TEST] 기록"], ["[TEST] 관찰"], []),
])
def test_preparation_uses_only_nonblank_memo(summaries, observations, expected):
    from app.modules.orchestration.missing_fields import preparation_fields

    fields = preparation_fields({"summaries": summaries, "observations": observations})
    assert fields == expected and "[TEST]" not in str(fields)


def test_response_fields_are_codes_and_absent_when_unused():
    from uuid import uuid4

    from pydantic import ValidationError

    from app.api.schemas.agent_reviews import StaffReview
    from app.api.schemas.views import NoteList

    page = dict(items=[], total=0, page=1, size=20)
    child = str(uuid4())
    assert "missing_fields" not in NoteList(**page).model_dump(mode="json")
    assert NoteList(**page, missing_fields={child: ["photo"]}).model_dump(mode="json")["missing_fields"] == {
        child: ["photo"]}
    review = dict(id=uuid4(), version=1, kind="director_report", reason="[TEST] 요지", allowed_actions=[],
                  target=dict(work_type="consult_prep", source_kind="consult_prep", source_id=str(uuid4()),
                              card_id=None, daily_note_id=None, consultation_note_id=None))
    assert "missing_fields" not in StaffReview(**review).model_dump(mode="json")
    assert StaffReview(**review, missing_fields=["observation"]).model_dump()["missing_fields"] == ["observation"]
    with pytest.raises(ValidationError):
        NoteList(**page, missing_fields={child: ["[TEST] 원문"]})
    with pytest.raises(ValidationError):
        StaffReview(**review, missing_fields=["[TEST] 원문"])
