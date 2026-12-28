"""[TEST] 녹음 정리에 실패했을 때 담임에게 보이는 말. 정해 둔 사유는 그대로, 오류 이름은 감춰요."""

from datetime import datetime
from uuid import uuid4

import pytest

from app.core import consultation_notes as notes
from app.core.schedule import KST


def shown(reason, **row):
    now = datetime.now(KST)
    base = dict(id=uuid4(), booking_id=uuid4(), status="failed", ai_original=None, content=None, failure_reason=reason,
                created_by=uuid4(), created_at=now, updated_at=now, confirmed_by=None, confirmed_at=None)
    return notes._out({**base, **row}).get("failure_message")


@pytest.mark.parametrize("reason", [
    notes.consent_problem(None, lambda _: True), notes.consent_problem("[TEST] 보호자", lambda _: False),
    notes.QUEUE_FAILED, notes.NO_SUMMARY])
def test_known_reason_is_told_as_it_is(reason):
    assert shown(reason) == reason


def test_error_name_is_hidden_and_the_kept_result_decides_the_message():
    broken = "음성 분석 실패: RuntimeError. 음성을 다시 올려 주세요."
    assert "RuntimeError" not in shown(broken) and "녹음" in shown(broken)
    assert shown(broken, ai_original={"transcript": "[TEST] 받아쓴 글", "content": None}) == notes.NO_SUMMARY


def test_no_failure_no_message():
    assert shown(None, status="pending") is None
