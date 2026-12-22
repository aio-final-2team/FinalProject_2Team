"""사진·특징값·얼굴 위치를 복사하지 않고 처리 건수만 남긴다."""

import logging
import os
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from itertools import combinations
from time import monotonic

log = logging.getLogger(__name__)
MODEL = "buffalo_l"
SIZE = (640, 640)
_preview = ContextVar("photo_preview", default=None)


def detection(detect):
    @wraps(detect)
    def timed(image_bytes):
        start = monotonic()
        backend = os.getenv("PHOTO_AI_BACKEND", "fixture")
        found = detect(image_bytes)
        real = backend == "insightface"
        log.info("backend=%s model=%s detection_size=%s elapsed_ms=%d face_count=%d",
                 backend, MODEL if real else backend, SIZE if real else None, round((monotonic()-start)*1000), len(found))
        return found
    return timed


@contextmanager
def preview():
    """저장하지 않는 미리 판정은 건수에 넣지 않아 사진 한 장이 두 번 세지지 않게 한다. 그 결과를 그대로 저장하면 count로 센다."""
    held = []
    token = _preview.set(held)
    try:
        yield held
    finally:
        _preview.reset(token)


def compare(probabilities, candidates, *, recalculated=False):
    if candidates:
        row = recalculated, max(probabilities, key=probabilities.get) != candidates[0][0]
        held = _preview.get()
        count([row]) if held is None else held.append(row)


def count(rows):
    for recalculated, mismatch in rows:
        log.info("recalculated=%s compared_count=1 top1_mismatch_count=%d", recalculated, mismatch)


def bands(candidates, cosine, probability_cut, cosine_cut):
    """1위 후보와 직접 비교하지 않은 전체 표본 최댓값은 후보 코사인으로 쓰지 않는다."""
    def interval(score, cut):
        if score is None:
            return None
        lower = round(cut * 100)
        return f"lt_{lower}" if score < cut else f"{lower}_74" if score < .75 else "ge_75"

    return dict(probability_band=interval(candidates[0][1] if candidates else None, probability_cut),
                cosine_band=interval(cosine, cosine_cut))


def reread(overlap=None, skip=None):
    band = None if overlap is None else "lt_50" if overlap < .5 else "50_74" if overlap < .75 else "ge_75"
    log.info("overlap_band=%s result=%s skip_code=%s", band, "skip" if skip else "ok", skip)


class Groups(list):
    """묶음 원소와 순서는 그대로 두고 해시를 버리기 전에 거리만 센다."""

    def __init__(self, groups, hashes):
        super().__init__(groups)
        counts = Counter((hashes[a] ^ hashes[b]).bit_count() for group in self for a, b in combinations(group, 2))
        self.pairs = [dict(distance_band=str(d), pairs=count) for d, count in sorted(counts.items())]
