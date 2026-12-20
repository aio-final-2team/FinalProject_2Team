"""배포에서는 예외·메타데이터의 전송 보호가 검증될 때까지 추적을 끈다."""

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
    # 설치 SDK의 숨김 설정은 error/metadata를 보호하지 않는다.
    # 모든 production 추적 경로를 닫고, 검증된 전송 계층이 생길 때만 다시 허용한다.
    from langsmith import run_trees, utils

    for prefix in ("LANGSMITH", "LANGCHAIN"):
        for name in ("TRACING", "TRACING_V2"):
            os.environ[f"{prefix}_{name}"] = "false"
    utils.get_env_var.cache_clear()
    run_trees.configure(enabled=False)
    if not _warned:
        logging.getLogger(__name__).warning("PII_TRACING_DISABLED", extra={"privacy_event": PrivacyEvent.TRACING_DISABLED})
        _warned = True
    return False
