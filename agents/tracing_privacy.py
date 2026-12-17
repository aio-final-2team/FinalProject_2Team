"""배포에서는 검증한 단일 LangSmith 대상과 입출력 숨김만 허용한다."""

import logging
import os

from enum import Enum


class PrivacyEvent(Enum):
    TRACING_DISABLED = "PII_TRACING_DISABLED"
    EXPIRED_REQUESTS = "expired_requests"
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
    prefixes = ("LANGSMITH", "LANGCHAIN")
    unsafe = any(os.getenv(f"{prefix}_HIDE_{part}", "true").lower() != "true"
                 for prefix in prefixes for part in ("INPUTS", "OUTPUTS"))
    unsafe |= any(os.getenv(f"{prefix}_ENDPOINT", "https://api.smith.langchain.com")
                  != "https://api.smith.langchain.com" or bool(os.getenv(f"{prefix}_RUNS_ENDPOINTS"))
                  for prefix in prefixes)
    unsafe |= any(os.getenv(f"LANGSMITH_{name}") for name in ("PROFILE", "CONFIG_FILE"))
    from langsmith import run_trees, utils

    # 기동 전에 만들어진 client는 숨김/대상 설정을 캐시한다. 검증할 수 없으면 끈다.
    unsafe |= getattr(run_trees, "_CLIENT", None) is not None
    if unsafe:
        for prefix in prefixes:
            for name in ("TRACING", "TRACING_V2"):
                os.environ[f"{prefix}_{name}"] = "false"
        utils.get_env_var.cache_clear()
        run_trees.configure(enabled=False)
        if not _warned:
            logging.getLogger(__name__).warning("PII_TRACING_DISABLED", extra={"privacy_event": PrivacyEvent.TRACING_DISABLED})
            _warned = True
        return False
    for prefix in prefixes:
        for part in ("INPUTS", "OUTPUTS"):
            os.environ[f"{prefix}_HIDE_{part}"] = "true"
    for prefix in prefixes:
        os.environ[f"{prefix}_ENDPOINT"] = "https://api.smith.langchain.com"
    utils.get_env_var.cache_clear()
    return True
