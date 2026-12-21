"""배포 추적은 명시적으로 허용할 때만 켜고 입출력은 숨긴다."""

import logging
import os

from enum import Enum


class PrivacyEvent(Enum):
    TRACING_DISABLED = "PII_TRACING_DISABLED"
    TRACING_ENABLED = "PII_TRACING_ENABLED"
    EXPIRED_REQUESTS = "expired_requests"
    EXPIRED_LOGS = "expired_logs"
    QUALITY_SCORING = "quality_scoring"
    MISSING_CARDS = "missing_cards"
    UNREAD_CARE = "unread_care"
    CLASS_PHOTOS = "class_photos"
    CONSULTATION_DRAFTS = "consultation_drafts"
    WITHDRAWN_CHILDREN = "withdrawn_children"
    DAILY_NOTE_DRAFTS = "daily_note_drafts"
    CARE_CANDIDATES = "care_candidates"
    DIRECTOR_REPORT = "director_report"
    AGENT_DISPATCH = "agent_dispatch"


_warned = False


def protect_tracing():
    global _warned
    if os.getenv("APP_ENV", "development").lower() not in ("prod", "production"):
        return True
    # shortcut: error/metadata는 숨겨지지 않는다. 전송 보호가 생기면 명시적 허용 정책을 재검토한다.
    enabled = (os.getenv("LANGSMITH_PRODUCTION_TRACING", "").strip().lower() == "on"
               and bool(os.getenv("LANGSMITH_API_KEY", "").strip()))
    for prefix in ("LANGSMITH", "LANGCHAIN"):
        for name in ("RUNS_ENDPOINTS", "ENDPOINT", "PROFILE", "CONFIG_FILE"):
            os.environ.pop(f"{prefix}_{name}", None)
        for name in ("TRACING", "TRACING_V2"):
            os.environ[f"{prefix}_{name}"] = "true" if enabled else "false"
        for name in ("HIDE_INPUTS", "HIDE_OUTPUTS"):
            os.environ[f"{prefix}_{name}"] = "true"
    from langsmith import run_trees, utils

    utils.get_env_var.cache_clear()
    run_trees.configure(client=None, enabled=enabled)
    if not _warned:
        if enabled:
            logging.getLogger(__name__).warning(
                "PII_TRACING_ENABLED: 예외 원문·metadata가 외부 LangSmith로 전송될 수 있어요. 입출력은 숨겨요.",
                extra={"privacy_event": PrivacyEvent.TRACING_ENABLED})
        else:
            logging.getLogger(__name__).warning("PII_TRACING_DISABLED", extra={"privacy_event": PrivacyEvent.TRACING_DISABLED})
        _warned = True
    return enabled
