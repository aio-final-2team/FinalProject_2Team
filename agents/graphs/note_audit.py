"""아이별 작성이 실제로 겹친 수와 제안에 남은 교사용 안내 수만 잰다."""

import logging
from functools import wraps
from threading import Lock

from agents.llm import ModelError


class Batch(dict):
    """실행 중 집계는 입력 키나 모델 인자에 추가하지 않는다."""
    peak = None


def observe(run, payload):
    if not isinstance(payload, Batch):
        return run
    active = 0
    lock = Lock()

    def measured(child):
        nonlocal active
        with lock:
            active += 1
            payload.peak = max(active, payload.peak or 0)
        try:
            return run(child)
        finally:
            with lock:
                active -= 1
    return measured


def candidates(items, default):
    def leaked(item):
        message = (item.check_note or "").strip() or default
        return message in item.text

    logging.getLogger(__name__).info("note_activity checked_count=%d leaked_check_note_count=%d", len(items),
                                     sum(map(leaked, items)))


def model(role):
    """실제 배치가 전달한 기록 함수를 쓴다. 단독 실행의 입력과 반환 형식은 그대로 둔다."""
    def decorate(fn):
        @wraps(fn)
        def measured(model, payload, child, *args, **kwargs):
            if not isinstance(payload, Batch):
                return fn(model, payload, child, *args, **kwargs)
            with payload.scope(child, role):
                try:
                    return fn(model, payload, child, *args, **kwargs)
                except ModelError:
                    if role == "checker":
                        payload.issues(["check_failed"])
                    raise
        return measured
    return decorate


def checked(payload, found, answer):
    if not isinstance(payload, Batch):
        return
    codes = [item["kind"] for item in found]
    missing = answer.get("safety_omissions")
    if isinstance(missing, list) and all(k in ("medication", "allergy", "accident") for k in missing):
        codes.extend(f"{k}_omitted" for k in missing)
    else:
        codes.append("safety_unassessed")
    payload.issues(codes)
