"""X-Request-ID 미들웨어(API 설계 문서 1.3).

영문·숫자·하이픈 8~64자의 요청 ID는 유지하고 나머지는 서버 UUID로 바꿔 응답 헤더와 오류에 함께 쓴다.
처리 못 한 예외도 여기서 500 INTERNAL_ERROR 형식으로 바꿔 헤더를 붙인다.
"""

import logging
import sys
from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from app.core.errors import error_response
from app.core.config import settings
from app.core.log_policy import is_debug
from app.core.log_redact import server_trace_id, valid_trace

active_trace_id = ContextVar("trace_id", default=None)
log = logging.getLogger("yuchion.api")
SERVICE_LOGGERS = ("yuchion", "app", "agents")
# shortcut: API 최근 500건만 보관해요. worker·영구 이력이 필요해지면 별도 수집기로 옮겨요.
qa_errors = deque(maxlen=500)


def _log_trace():
    return valid_trace(active_trace_id.get()) or str(server_trace_id.get() or uuid4())


class _ServiceFormatter(logging.Formatter):
    def format(self, record):
        if getattr(record, "_pii_redacted", False):
            return super().format(record)
        if record.name.partition(".")[0] not in SERVICE_LOGGERS or getattr(record, "has_location", False):
            return super().format(record)
        if record.exc_info:
            message = f"{record.levelname} {record.name} error_type={record.exc_info[0].__name__}"
        else:
            message = super().format(record)
        return f"{message} where={record.filename}:{record.lineno} trace_id={_log_trace()}"


def configure_logging():
    # httpx 등의 INFO에는 서비스 키가 붙은 URL이 들어갈 수 있어 우리 로거만 INFO를 연다.
    for name in SERVICE_LOGGERS:
        logging.getLogger(name).setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(logging.INFO if is_debug() else logging.WARNING)
    handler.setFormatter(_ServiceFormatter("%(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=logging.WARNING, handlers=[handler])


def log_failure(exc, service=None):
    """외부 장애는 호출한 곳, 처리하지 못한 오류는 QA와 같은 발생 위치를 남긴다."""
    tb = exc.__traceback__
    if not service:
        while tb.tb_next:
            tb = tb.tb_next
    where = f"{Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}"
    log.log(logging.WARNING if service else logging.ERROR,
            "error_type=%s where=%s trace_id=%s service=%s", type(exc).__name__, where,
            _log_trace(), service or "api", extra={"has_location": True}, exc_info=(type(exc), None, None))
    return where


async def request_id_middleware(request: Request, call_next):
    from app.core import access_log

    token = access_log.pending.set({})
    trace_id = valid_trace(request.headers.get("X-Request-ID")) or str(uuid4())
    request.state.trace_id = trace_id
    api_token = active_trace_id.set(trace_id)
    log_token = server_trace_id.set(valid_trace(request.headers.get("X-Request-ID")) or UUID(trace_id))
    try:
        try:
            response = await call_next(request)
        except Exception as exc:
            where = log_failure(exc)
            if settings.qa_tools:
                qa_errors.append({"trace_id": trace_id, "org_id": getattr(request.state, "qa_org_id", None),
                                  "at": datetime.now(timezone.utc), "method": request.method, "path": request.url.path,
                                  "status": 500, "error_type": type(exc).__name__, "where": where})
            response = error_response(request, 500, "INTERNAL_ERROR")
        if settings.data_backend == "db":
            await run_in_threadpool(access_log.finish, request, response.status_code)
        response.headers["X-Request-ID"] = trace_id
        return response
    finally:
        access_log.pending.reset(token)
        active_trace_id.reset(api_token)
        server_trace_id.reset(log_token)
