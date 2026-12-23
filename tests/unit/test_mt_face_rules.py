"""[TEST] 등록 입력·방향 평균·복구 기준은 원문 없이 검사해요."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from agents.photos import faces
from app.core.errors import ApiError


def test_means_require_all_five_groups_and_twenty_valid_faces(monkeypatch):
    from app.core import face_enrollment as rules
    from tests.integration.db.test_mt_face_enrollment import SLOTS, UNIT, detect, diverse_detector

    monkeypatch.setattr(faces, "detect", diverse_detector())
    used, means, reason = rules.extract(SLOTS, [b""] * 30)
    assert used == 30 and len(means) == 5 and reason is None
    assert np.allclose(means[0], UNIT[0])
    assert all(float(a @ b) < rules.DIRECTION_COSINE for i, a in enumerate(means) for b in means[i + 1:])
    shots = iter([[] if s["slot"].split("-")[0] in {"11", "0", "1"} else detect(UNIT[0]) for s in SLOTS])
    monkeypatch.setattr(faces, "detect", lambda _: next(shots))
    assert rules.extract(SLOTS, [b""] * 30)[2] == "directions"


def test_invalid_vectors_fail_without_entering_gallery(monkeypatch):
    from app.core import face_enrollment as rules
    from tests.integration.db.test_mt_face_enrollment import SLOTS

    for embedding in (np.zeros(512), np.full(512, np.nan), np.ones(511)):
        monkeypatch.setattr(faces, "detect", lambda _: [faces.Face([], .99, embedding)])
        assert rules.extract(SLOTS, [b""] * 30)[2] == "insufficient"


def test_processing_lease_can_expire_and_none_has_no_timestamp():
    from app.core import face_enrollment as rules

    old = datetime.now(timezone.utc) - timedelta(seconds=rules.PROCESS_SECONDS + 1)
    event = {"id": 1, "created_at": old, "detail": {"status": "processing", "used": 0, "total": 30}}
    assert rules.view(event)["status"] == "failed"
    assert rules.view(None) == dict(status="none", used=0, total=0, updated_at=None)


def test_slots_reject_duplicate_direction_and_nonfinite_angles():
    from app.core import face_enrollment as rules
    from tests.integration.db.test_mt_face_enrollment import SLOTS, jpeg

    for change in ({"slot": "0-small"}, {"yaw": float("nan")}, {"pitch": True}):
        with pytest.raises(ApiError):
            rules.validate([*SLOTS[:-1], {**SLOTS[-1], **change}], [jpeg()] * 30)


def test_failed_view_tells_the_reason_and_other_states_do_not():
    from app.core import face_enrollment as rules

    now = datetime.now(timezone.utc)
    detail = lambda status, reason=None: {"id": 1, "created_at": now, "detail": {"status": status, "used": 7, "total": 30, "reason": reason}}
    for saved, shown in (("insufficient", "few"), ("directions", "directions"), ("mismatch", "mismatch"),
                         ("detector_error", "error"), (None, "error"), ("처음 보는 값", "error")):
        assert rules.view(detail("failed", saved))["reason"] == shown
    for status in ("processing", "ready"):
        assert "reason" not in rules.view(detail(status))
    assert "reason" not in rules.view(None)
    old = {"id": 1, "created_at": now - timedelta(seconds=rules.PROCESS_SECONDS + 1), "detail": {"status": "processing", "used": 0, "total": 30}}
    assert rules.view(old)["reason"] == "error"  # 정리 중에 시간이 넘으면 서버가 끝내지 못한 거예요
