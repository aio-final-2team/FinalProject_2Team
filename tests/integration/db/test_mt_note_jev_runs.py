"""[TEST] 반 사진의 외부 흐림 확인도 부른 때만 한 행 남고, 기록 실패가 사진 정리를 막지 않는다."""

from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import text

from agents.photos import jev
from app.core import ai_runs, class_photos as rules
from tests.integration.api.test_fx_consent_roster import complete_roster
from tests.integration.db.test_class_photos import created, photo_env as photo_env


@pytest.mark.parametrize("photo_env", ["db"], indirect=True)
@pytest.mark.parametrize("case", ["ok", "failed", "no_consent", "record_down"])
def test_blur_call_is_recorded_once(photo_env, seeded_db, monkeypatch, case):
    if case != "no_consent":
        complete_roster("db")
    if case == "record_down":
        monkeypatch.setattr(ai_runs, "write", Mock(side_effect=OSError("[TEST] 기록 실패")))
    monkeypatch.setenv("TYPESAFE_API_KEY", "[TEST]")
    monkeypatch.setattr(jev, "_ask", AsyncMock(side_effect=TimeoutError("[TEST]") if case == "failed" else [.6]))
    monkeypatch.setattr(rules.quality, "blur_score", lambda data: 150)
    photo = created(photo_env)
    assert photo["status"] == ("blurry" if case in ("ok", "record_down") else "ready")
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT role,model,outcome,error_type,target_id FROM ai_runs")).all()
    assert rows == ([("blur", jev.MODEL, case, "TimeoutError" if case == "failed" else None, str(photo["id"]))]
                    if case in ("ok", "failed") else [])
