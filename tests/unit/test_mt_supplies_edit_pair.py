"""[TEST] 수정량 비교에서 준비물 줄을 맞추는 규칙. DB 없이 경계만 본다."""

import pytest

from app.core.log_policy import edit_metrics
from app.modules.daily_notes.audit import edit_pair


def line(key, value, source="teacher_input"):
    return dict(key=key, label=key, value=value, source=dict(type=source))


DAY, MEAL = line("day", "[TEST] 하루"), line("meal", "[TEST] 식단", "document")


@pytest.mark.parametrize(("before", "after", "supplies", "unchanged"), [
    ([DAY, MEAL], [DAY, MEAL, line("supplies", "수건")], "수건", True),
    ([DAY, line("supplies", "수건"), MEAL], [DAY, MEAL, line("supplies", "수건")], "수건", True),
    ([DAY, line("supplies", "수건\n\n물통")], [DAY, line("supplies", "수건", "document"), line("supplies", "물통", "document")], "", True),
    ([DAY, MEAL], [DAY, MEAL, line("supplies", "물통")], "수건", False),
    ([DAY, line("supplies", "수건")], [DAY], "수건", False),
    ([DAY, MEAL], [line("day", "[TEST] 고친 하루"), MEAL, line("supplies", "수건")], "수건", False),
    ([DAY, MEAL], [DAY, MEAL], "", True),
])
def test_only_teacher_changes_count(before, after, supplies, unchanged):
    pair = edit_pair(dict(ai_original=dict(items=before), content=dict(items=after)), supplies)
    assert edit_metrics(*pair)["unchanged"] is unchanged


def test_missing_original_does_not_break_sending():
    assert edit_metrics(*edit_pair(dict(ai_original={}, content=dict(items=[DAY, line("supplies", "수건")])), "수건"))
