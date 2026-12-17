"""출력 직전 원문·ID·경로·추가 필드를 버리고 오류 종류와 서버 추적만 남긴다."""

import hashlib
import logging
import sys
import threading
from contextvars import ContextVar
from weakref import WeakKeyDictionary
from uuid import UUID, uuid4

from agents.tracing_privacy import PrivacyEvent

server_trace_id = ContextVar("server_log_trace_id", default=None)

_metadata = WeakKeyDictionary()
_metadata_lock = threading.RLock()


def redact_for_log(value, *, error_type=None, trace_id=None):
    # 임의 문자열의 일부만 가리면 이름·자유 글·새 경로 형식을 놓친다.
    kind = error_type.__name__ if isinstance(error_type, type) and issubclass(error_type, BaseException) else "None"
    kind = kind if kind.isascii() and kind.isidentifier() else "Exception"
    trace = trace_id if isinstance(trace_id, UUID) else uuid4()
    return f"[redacted] error_type={kind} trace_id={trace}"


class PrivacyFilter(logging.Filter):
    def filter(self, record):
        with _metadata_lock:
            cached = _metadata.get(record)
            if cached is None:
                error = (record.exc_info or sys.exc_info())[0]
                trace = server_trace_id.get() or uuid4()
                event = hashlib.sha256(f"{record.pathname}:{record.lineno}".encode()).digest()[:6]
                code = record.__dict__.get("privacy_event")
                cached = (error, trace, event, code if isinstance(code, PrivacyEvent) else None)
                _metadata[record] = cached
        error, trace, event, code = cached
        safe = logging.LogRecord("service", record.levelno, "[redacted]", 0,
                                redact_for_log(record.msg, error_type=error, trace_id=trace), (), None)
        safe.created, safe.msecs, safe.relativeCreated = record.created, record.msecs, record.relativeCreated
        safe.funcName = safe.module = safe.filename = "[redacted]"
        if hasattr(safe, "taskName"):
            safe.taskName = "[redacted]"
        safe.threadName = safe.processName = "[redacted]"
        if code is not None:
            safe.msg += " " + code.value
        safe.msg += f" event={event.hex()}"
        # extra에도 원문이 들어갈 수 있어 전체 허용 목록을 새 레코드로 만든다.
        record.__dict__.clear()
        record.__dict__.update(safe.__dict__)
        return True


privacy_filter = PrivacyFilter()


def _protect_handler(handler):
    if privacy_filter not in handler.filters:
        handler.addFilter(privacy_filter)
    # Uvicorn AccessFormatter는 원래 URL/주소 args를 요구하므로 안전한 공통 형식을 쓴다.
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))


def install_log_redaction():
    """현재·이후 핸들러 모두 보호한다. 로깅 재설정/Celery 초기화 뒤에도 다시 호출 가능."""
    if not getattr(logging.Logger.addHandler, "_pii_protected", False):
        original = logging.Logger.addHandler

        def add_handler(logger, handler):
            _protect_handler(handler)
            original(logger, handler)

        add_handler._pii_protected = True
        logging.Logger.addHandler = add_handler
    for logger in (logging.root, *logging.root.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            for handler in logger.handlers:
                _protect_handler(handler)
    if logging.lastResort is not None:
        _protect_handler(logging.lastResort)


def _uncaught(kind, error, tb):
    logging.getLogger("service").critical("uncaught", exc_info=(kind, error, tb))


def install_process_privacy():
    install_log_redaction()
    sys.excepthook = _uncaught
    threading.excepthook = lambda args: _uncaught(args.exc_type, args.exc_value, args.exc_traceback)
