"""[TEST] 상담 분석이 실패해도 원본 내용은 숨기고 다시 올릴 방법만 안내한다."""

import pytest

from app.core import consultation_notes
from app.modules.consultations import preparation
from app.modules.orchestration.interfaces import WorkItem
from tests.integration.db.test_a_schedule import booked as booked, recorded as recorded


def test_summary_failure_does_not_require_simulated_audio(booked, recorded, monkeypatch):
    def fail(note, *, check_injection):
        assert check_injection
        raise OSError("[TEST] 비공개 녹취")

    monkeypatch.setattr(consultation_notes, "analyze", fail)
    with pytest.raises(OSError, match="비공개 녹취"):
        preparation.summarize_consultation(recorded, WorkItem(1, "consult_summary"))
    booking, teacher = booked
    note = consultation_notes.detail(teacher, booking)
    assert note["status"] == "failed"
    assert note["failure_reason"] == "음성 분석 실패: OSError. 음성을 다시 올려 주세요."
