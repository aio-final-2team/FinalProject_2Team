"""돌봄 처리 결과 한 줄과 요청 의도 읽기 규칙."""

import pytest

from app.core.care import note_result, request_intent, result_line


@pytest.mark.parametrize("req_type,expected", [
    ("medication", "투약 완료 처리했어요"),
    ("pickup", "귀가 요청을 완료 처리했어요"),
])
def test_blank_result_is_a_fixed_sentence_without_time(req_type, expected):
    # 완료 시각은 버튼을 누른 때라 실제 투약·인계 시각이 아니에요. 기본 문장에 시각을 넣지 않아요.
    for blank in (None, "", "   \n"):
        assert result_line(req_type, blank) == expected


def test_teacher_result_is_kept_trimmed():
    assert result_line("medication", "  [TEST] 점심 뒤 시럽 5mL 먹였어요\n") == "[TEST] 점심 뒤 시럽 5mL 먹였어요"


def test_note_result_masks_before_model_and_keeps_missing_as_none():
    assert note_result("[TEST] 이모(010-1234-5678)께 인계했어요") == "[TEST] 이모([전화번호])께 인계했어요"
    assert note_result(None) is None


@pytest.mark.parametrize("req_type,stored,expected", [
    ("medication", None, "ask"), ("pickup", "notice", "ask"),
    ("inquiry", "notice", "notice"), ("inquiry", None, None), ("complaint", "ask", "ask"),
])
def test_care_requests_are_always_ask_and_others_keep_ai_value(req_type, stored, expected):
    assert request_intent(req_type, stored) == expected
