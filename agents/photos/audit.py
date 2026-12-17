"""사진·특징값·얼굴 위치를 복사하지 않고 처리 건수만 남긴다."""

import logging
import os
from collections import Counter
from functools import wraps
from itertools import combinations
from time import monotonic

log = logging.getLogger(__name__)
MODEL = "buffalo_l"
SIZE = (640, 640)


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


def compare(probabilities, candidates, *, recalculated=False):
    if candidates:
        log.info("recalculated=%s compared_count=1 top1_mismatch_count=%d", recalculated,
                 max(probabilities, key=probabilities.get) != candidates[0][0])


def reread(overlap=None, skip=None):
    band = None if overlap is None else "lt_50" if overlap < .5 else "50_74" if overlap < .75 else "ge_75"
    log.info("overlap_band=%s result=%s skip_code=%s", band, "skip" if skip else "ok", skip)


class Groups(list):
    """묶음 원소와 순서는 그대로 두고 해시를 버리기 전에 거리만 센다."""

    def __init__(self, groups, hashes):
        super().__init__(groups)
        counts = Counter((hashes[a] ^ hashes[b]).bit_count() for group in self for a, b in combinations(group, 2))
        self.pairs = [dict(distance_band=str(d), pairs=count) for d, count in sorted(counts.items())]
