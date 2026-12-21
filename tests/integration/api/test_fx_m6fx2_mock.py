"""[TEST] 저장소가 없는 mock 창구는 명시적으로 거절한다."""

import pytest

from app.mock import seed


@pytest.mark.parametrize("path,extra", [("close", {}), ("revisions", dict(activities="[TEST] 활동", supplies=""))])
def test_mock_new_closing_is_not_accepted(client, teacher, path, extra):
    body = dict(classroom_id=str(seed.CLASS_STAR), note_date="2026-12-01", **extra)
    result = client.post("/api/v1/daily-notes/" + path, headers=teacher, json=body)
    assert result.status_code == 404
    assert result.json()["error"]["code"] == "NOT_FOUND"
