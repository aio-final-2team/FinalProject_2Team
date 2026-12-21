"""실제 미들웨어와 예외 응답을 통과한 표지 값이 로그에는 남지 않는다."""

import io
import logging
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.main import app
from app.core.request_id import active_trace_id
from app.core.log_redact import server_trace_id

MARKER = "평문검사-홍길동-010-0000-4321"
CLIENT_TRACE = "client-pii-trace-010-0000-4321@example.com"


@pytest.mark.parametrize("client_trace", ["test-request", CLIENT_TRACE])
def test_private_request_and_unsafe_trace_never_appear_in_error_logs(monkeypatch, client_trace):
    # 테스트 동안 라우터 안에서만 예외를 만들어 제품 경로/계약을 추가하지 않는다.
    original = app.router.middleware_stack

    async def fail(scope, receive, send):
        if scope["type"] != "http":
            return await original(scope, receive, send)
        request = Request(scope, receive)
        body = await request.body()
        assert MARKER in body.decode()
        assert request.headers["X-Request-ID"] == client_trace
        logging.getLogger("agents.graphs.daily_note").error("child_id=%s /media/%s", MARKER, MARKER)
        raise RuntimeError(body.decode())

    monkeypatch.setattr(app.router, "middleware_stack", fail)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logging.root.addHandler(handler)
    api_before, log_before = active_trace_id.get(), server_trace_id.get()
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            result = client.post("/api/v1/requests/" + MARKER, content=MARKER,
                                 headers={"X-Request-ID": client_trace})
        assert result.status_code == 500
        if client_trace == CLIENT_TRACE:
            UUID(result.headers["X-Request-ID"])
        else:
            assert result.headers["X-Request-ID"] == client_trace
        assert result.json()["error"]["code"] == "INTERNAL_ERROR"
        assert result.json()["error"]["trace_id"] == result.headers["X-Request-ID"]
        output = stream.getvalue()
        assert CLIENT_TRACE not in output and MARKER not in output
        assert "/media/" + MARKER not in output and "/api/v1/requests/" + MARKER not in output
        assert "RuntimeError" in output
        traces = [line.rsplit("trace_id=", 1)[1].split()[0] for line in output.splitlines()]
        assert len(traces) >= 2
        assert traces[0] == traces[1] == result.headers["X-Request-ID"]
        assert active_trace_id.get() == api_before and server_trace_id.get() == log_before
    finally:
        logging.root.removeHandler(handler)
