"""[TEST] 500 응답, 운영 로그, QA 오류 큐에 같은 추적 ID를 쓴다."""

from collections import deque
from dataclasses import replace

import pytest

from app.core import request_id
from app.main import app

PRIVATE = "[TEST] 비공개 상담 본문"


@pytest.mark.parametrize("qa", [True, False])
def test_500_one_safe_line_and_same_qa_shape(client, caplog, monkeypatch, qa):
    monkeypatch.setattr(request_id, "settings", replace(request_id.settings, qa_tools=qa))
    monkeypatch.setattr(request_id, "qa_errors", deque(maxlen=500))

    def fail():
        raise RuntimeError(PRIVATE)

    route_count = len(app.router.routes)
    app.add_api_route("/_test_mt_error", fail, methods=["GET"])
    try:
        response = client.get("/_test_mt_error", headers={"X-Request-ID": "test-500"})
    finally:
        del app.router.routes[route_count:]
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == response.json()["error"]["trace_id"] == "test-500"
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert PRIVATE not in caplog.text + response.text + repr(request_id.qa_errors)
    errors = [r for r in caplog.records if r.name == "yuchion.api"]
    assert len(errors) == 1 and not errors[0].exc_info
    line = errors[0].getMessage()
    assert len(line.splitlines()) == 1 and "error_type=RuntimeError" in line and "trace_id=test-500" in line
    assert "where=test_mt_base_errors.py:" in line
    assert len(request_id.qa_errors) == int(qa)
    if qa:
        error = request_id.qa_errors[0]
        assert set(error) == {"trace_id", "org_id", "at", "method", "path", "status", "error_type", "where"}
        assert error["where"] in line and error["trace_id"] == "test-500" and error["status"] == 500
