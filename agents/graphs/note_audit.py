"""아이별 작성이 실제로 겹친 수와 제안에 남은 교사용 안내 수만 잰다."""

import logging
from threading import Lock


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
