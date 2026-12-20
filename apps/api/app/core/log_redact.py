"""고정 운영 문구는 보존하고 값·예외 원문·ID·경로·추가 필드를 가린다."""

import ast
import hashlib
import logging
import re
import sys
import threading
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from weakref import WeakKeyDictionary
from uuid import UUID, uuid4

from agents import tracing_privacy
from agents.tracing_privacy import PrivacyEvent
from app.core.startup_errors import StartupConfigurationError

server_trace_id = ContextVar("server_log_trace_id", default=None)

_metadata = WeakKeyDictionary()
_metadata_lock = threading.RLock()
_root = Path(tracing_privacy.__file__).resolve().parents[1]


@lru_cache(maxsize=256)
def _templates(path):
    """앱이 작성한 소스의 리터럴만 보존한다. 외부 로거의 완성 메시지는 가린다."""
    source = Path(path).resolve()
    if not any(source.is_relative_to(_root / folder) for folder in ("apps", "app", "agents", "tools")):
        return ()
    try:
        tree = ast.parse(source.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeError):
        return ()
    templates = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in ("debug", "info", "warning", "error", "exception", "critical", "warn", "fatal", "log"):
            continue
        index = 1 if node.func.attr == "log" else 0
        if len(node.args) > index and isinstance(node.args[index], ast.Constant) and type(node.args[index].value) is str:
            templates.append((node.lineno, node.end_lineno, node.args[index].value))
    return tuple(templates)


def _message(record):
    if type(record.msg) is str and any(start <= record.lineno <= end and record.msg == template
                                      for start, end, template in _templates(record.pathname)):
        # 값의 __str__·__repr__ 및 %d 같은 서식도 평가하지 않는다.
        return record.msg if not record.args else re.sub(r"%(?:\([^)]+\))?[#0\- +]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[hlL]?[diouxXeEfFgGcrsab]", "[redacted]", record.msg)
    return "[redacted]"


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
                error = record.exc_info[0] if record.exc_info else None
                trace = server_trace_id.get() or uuid4()
                event = hashlib.sha256(f"{record.pathname}:{record.lineno}".encode()).digest()[:6]
                code = record.__dict__.get("privacy_event")
                exception = record.exc_info[1] if record.exc_info else None
                diagnostic = ""
                if isinstance(exception, StartupConfigurationError):
                    diagnostic = " ValueError: " + str(exception)
                # API 오류의 자유 message/details는 버리고 서버가 정의한 코드만 남긴다.
                from app.core.errors import ApiError, DEFAULT_MESSAGES
                api_code = getattr(exception, "code", None) if isinstance(exception, ApiError) else record.__dict__.get("code")
                if (type(api_code) is str and api_code.isascii() and api_code.isidentifier() and api_code.isupper()
                        and (isinstance(exception, ApiError) or api_code in DEFAULT_MESSAGES)):
                    diagnostic += " code=" + api_code
                cached = (error, trace, event, code if isinstance(code, PrivacyEvent) else None,
                          _message(record), diagnostic)
                _metadata[record] = cached
        error, trace, event, code, message, diagnostic = cached
        safe = logging.LogRecord(record.name, record.levelno, "[redacted]", 0,
                                message + " " + redact_for_log(None, error_type=error, trace_id=trace) + diagnostic, (), None)
        safe.created, safe.msecs, safe.relativeCreated = record.created, record.msecs, record.relativeCreated
        safe.funcName = safe.module = safe.filename = "[redacted]"
        if hasattr(safe, "taskName"):
            safe.taskName = "[redacted]"
        safe.threadName = safe.processName = "[redacted]"
        if code is not None and code.value not in message:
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
    if handler.formatter is None or type(handler.formatter).__name__ in ("AccessFormatter", "TaskFormatter"):
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))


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
