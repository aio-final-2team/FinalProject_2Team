"""고정 운영 문구·정형 관측값은 보존하고 자유 글·예외 원문을 가린다."""

import ast
import hashlib
import logging
import re
import sys
import threading
from contextvars import ContextVar
from datetime import date, datetime
from enum import Enum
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
_identifier = re.compile(r"[A-Za-z_][A-Za-z0-9_.:\-]{0,63}")
_trace = re.compile(r"[A-Za-z0-9-]{8,64}")
_format = re.compile(r"%%|%(?:\([^)]+\))?[#0\- +]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[hlL]?[diouxXeEfFgGcrsab]")
_record_fields = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__)


def valid_trace(value):
    return value if type(value) is str and _trace.fullmatch(value) else None


def _value(value, depth=0):
    if depth > 10:
        return "[redacted]"
    if isinstance(value, Enum):
        return _value(value.value, depth + 1)
    if value is None or type(value) in (bool, int, float):
        return value
    if type(value) is str:
        return value if _identifier.fullmatch(value) else "[redacted]"
    if type(value) is UUID:
        return str(value)
    if type(value) in (date, datetime):
        return value.isoformat()
    if type(value) in (list, tuple):
        return type(value)(_value(item, depth + 1) for item in value)
    if type(value) is dict:
        return {_value(key, depth + 1): _value(item, depth + 1) for key, item in value.items()}
    return "[redacted]"


@lru_cache(maxsize=256)
def _templates(path):
    """앱이 작성한 소스의 리터럴만 보존한다. 외부 로거의 완성 메시지는 가린다."""
    source = Path(path).resolve()
    if not any(source.is_relative_to(_root / folder) for folder in ("apps", "app", "agents", "tools", "tests")):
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
        if not record.args:
            return record.msg
        args = iter((record.args,)) if type(record.args) is dict else iter(record.args)

        def substitute(match):
            spec = match.group()
            if spec == "%%":
                return "%"
            try:
                if spec.startswith("%("):
                    key = spec[2:spec.index(")")]
                    return spec % {key: _value(record.args[key])}
                values = tuple(_value(next(args, "[redacted]")) for _ in range(spec.count("*") + 1))
                return spec % values
            except (TypeError, ValueError, KeyError, StopIteration, OverflowError):
                return "[redacted]"

        return _format.sub(substitute, record.msg)
    return "[redacted]"


def redact_for_log(value, *, error_type=None, trace_id=None):
    # 임의 문자열의 일부만 가리면 이름·자유 글·새 경로 형식을 놓친다.
    kind = error_type.__name__ if isinstance(error_type, type) and issubclass(error_type, BaseException) else "None"
    kind = kind if kind.isascii() and kind.isidentifier() else "Exception"
    trace = trace_id if type(trace_id) is UUID else valid_trace(trace_id) or uuid4()
    return f"[redacted] error_type={kind} trace_id={trace}"


class PrivacyFilter(logging.Filter):
    def filter(self, record):
        with _metadata_lock:
            cached = _metadata.get(record)
            if cached is None:
                error = record.exc_info[0] if record.exc_info else None
                request_module = sys.modules.get("app.core.request_id")
                active_trace = getattr(request_module, "active_trace_id", None)
                trace = server_trace_id.get() or valid_trace(active_trace.get() if active_trace else None) or uuid4()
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
                source = record.pathname if type(record.pathname) is str and _templates(record.pathname) else "[redacted]"
                extras = {_value(key): _value(value) for key, value in record.__dict__.items() if key not in _record_fields}
                cached = (error, trace, event, code if isinstance(code, PrivacyEvent) else None,
                          _message(record), diagnostic, source, record.lineno, extras)
                _metadata[record] = cached
        error, trace, event, code, message, diagnostic, source, line, extras = cached
        safe = logging.LogRecord(record.name, record.levelno, source, line if source != "[redacted]" else 0,
                                message + " " + redact_for_log(None, error_type=error, trace_id=trace) + diagnostic, (), None)
        safe.created, safe.msecs, safe.relativeCreated = record.created, record.msecs, record.relativeCreated
        safe.funcName = "[redacted]"
        if hasattr(safe, "taskName"):
            safe.taskName = "[redacted]"
        safe.threadName = safe.processName = "[redacted]"
        if code is not None and code.value not in message:
            safe.msg += " " + code.value
        safe.msg += f" event={event.hex()}"
        if source != "[redacted]" and not extras.get("has_location"):
            safe.msg += f" where={safe.filename}:{safe.lineno}"
        safe.__dict__.update(extras)
        safe._pii_redacted = True
        # extra도 같은 값 규칙으로 가리고 traceback·stack 원문은 버린다.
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
