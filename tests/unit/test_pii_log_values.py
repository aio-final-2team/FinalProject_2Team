"""[TEST] 정형 관측값은 보이고 자유 글·개인정보는 모든 로그 창구에서 가려진다."""

import asyncio
import io
import json
import logging
from datetime import date, datetime, timezone
from enum import Enum
from uuid import UUID

import pytest
from fastapi import Request
from starlette.responses import Response

from app.core import log_redact, request_id


class State(Enum):
    READY = "ready"
    PRIVATE = "평문검사-상태"


@pytest.mark.parametrize("value,expected", [
    (17, 17), (2.5, 2.5), (False, False), (None, None),
    (UUID(int=1), str(UUID(int=1))), (date(2021, 2, 17), "2021-02-17"),
    (datetime(2026, 12, 21, tzinfo=timezone.utc), "2026-12-21T00:00:00+00:00"),
    (State.READY, "ready"), (State.PRIVATE, "[redacted]"),
    ("KAKAO_AUTH_FAILED", "KAKAO_AUTH_FAILED"), ("default", "default"),
    ("worker.queue:step-failed", "worker.queue:step-failed"), ("a" * 64, "a" * 64),
    ("a" * 65, "[redacted]"), ("홍길동", "[redacted]"), ("Hong Gil Dong", "[redacted]"),
    ("010-0000-4321", "[redacted]"), ("01000004321", "[redacted]"),
    ("user@example.com", "[redacted]"), ("2021-02-17", "[redacted]"),
    ("12345", "[redacted]"), ("/media/private.jpg", "[redacted]"),
    ("kakao-id-평문검사", "[redacted]"), ("a\ninjected", "[redacted]"),
])
def test_log_value_contract(value, expected):
    assert log_redact._value(value) == expected


def test_nested_values_and_repr_never_evaluate_private_objects():
    class Private:
        def __str__(self):
            pytest.fail("개인 객체의 str을 호출했어요")

        def __repr__(self):
            pytest.fail("개인 객체의 repr을 호출했어요")

    values = {"counts": [1, (False, "전화 010-0000-4321", Private())], "홍길동": State.PRIVATE}
    assert log_redact._value(values) == {
        "counts": [1, (False, "[redacted]", "[redacted]")], "[redacted]": "[redacted]"}
    cyclic = []
    cyclic.append(cyclic)
    assert "[redacted]" in str(log_redact._value(cyclic))


def test_markers_absent_from_args_extra_exceptions_and_repr(caplog):
    markers = ["평문검사-홍길동", "010-0000-4321", "01000004321", "평문검사-카카오",
               "private@example.com", "2021-02-17"]
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    logger = logging.getLogger("app.privacy")
    logger.addHandler(handler)
    try:
        for marker in markers:
            try:
                raise RuntimeError(marker)
            except RuntimeError:
                logger.exception("count=%d state=%s value=%s repr=%r", 3, State.READY, marker,
                                 {"nested": [marker]}, extra={"payload": {marker: [marker]}, "value": marker},
                                 stack_info=True)
        records = [record for record in caplog.records if record.name == "app.privacy"]
        assert len(records) == len(markers)
        serialized = output.getvalue() + json.dumps([record.__dict__ for record in records], ensure_ascii=False)
        assert all(marker not in serialized for marker in markers)
        assert "count=3 state=ready" in output.getvalue() and "RuntimeError" in output.getvalue()
        assert all(record.payload == {"[redacted]": ["[redacted]"]} for record in records)
        assert "Traceback" not in serialized
    finally:
        logger.removeHandler(handler)


def test_numeric_mapping_and_star_formats_preserve_safe_values(caplog):
    logger = logging.getLogger("app.privacy")
    logger.warning("count=%d ratio=%.2f text=%r padded=%*.*f %%", 4, 1.25, "홍길동", 6, 2, 2.5)
    assert "count=4 ratio=1.25 text='[redacted]' padded=  2.50 %" in caplog.text
    logger.warning("status=%(status)s count=%(count)d private=%(private)r",
                   {"status": "ready", "count": 5, "private": "홍길동"})
    assert "status=ready count=5 private='[redacted]'" in caplog.text


@pytest.mark.parametrize("client", ["test-request", "A" * 8, "9" * 64, "bad", "A" * 65,
                                   "bad_trace_123", "bad.trace:123", "trace@example.com", "bad\ntrace"])
def test_trace_validation_response_log_and_context_reset(client):
    before = request_id.active_trace_id.get(), log_redact.server_trace_id.get()
    observed = []
    request = Request({"type": "http", "method": "GET", "path": "/",
                       "headers": [(b"x-request-id", client.encode())]})

    async def respond(request):
        observed.append((request.state.trace_id, log_redact.server_trace_id.get()))
        return Response()

    response = asyncio.run(request_id.request_id_middleware(request, respond))
    trace = response.headers["X-Request-ID"]
    if log_redact.valid_trace(client):
        assert trace == client
    else:
        UUID(trace)
        assert trace != client
    assert observed[0][0] == str(observed[0][1]) == trace
    assert (request_id.active_trace_id.get(), log_redact.server_trace_id.get()) == before
