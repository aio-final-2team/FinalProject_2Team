"""반 사진 분석·검토와 업로드 집계. 업무 동의와 전송 권한은 바꾸지 않는다."""

import json
import logging
from collections import defaultdict
from functools import wraps
from inspect import signature
from uuid import UUID

from sqlalchemy import text

from agents.photos.quality import BLUR_THRESHOLD
from app.core.log_policy import best_effort, identifier
from app.core.request_id import active_trace_id

log = logging.getLogger(__name__)


def band(n):
    if n is None:
        return "unknown"
    if n < 2:
        return str(n)
    low = 1 << (n.bit_length() - 1)
    return f"{low}-{2*low-1}"


def upload(source):
    def wrap(fn):
        @wraps(fn)
        async def measured(*args, **kwargs):
            request = signature(fn).bind(*args, **kwargs).arguments["request"]
            result = "ok"
            try:
                return await fn(*args, **kwargs)
            except Exception as error:
                result = getattr(error, "status", 500)
                raise
            finally:
                count, size = getattr(request.state, "photo_totals", (None, None))
                log.info("photo_upload source=%s file_count_band=%s size_band=%s result=%s",
                         source, band(count), band(size), result)
        return measured
    return wrap


def files(request, items):
    sizes = [getattr(f, "size", None) for f in items]
    request.state.photo_totals = len(items), None if None in sizes else sum(sizes)


def blur(score, *, extra_blur=None, timeout=None):
    log.info("first_pass=%s rechecked=%s extra_blur=%s timeout=%s", score >= BLUR_THRESHOLD,
             extra_blur is not None or timeout is not None, extra_blur, timeout)


def record_group_review(conn, user, post_id, decisions):
    """교사가 검토한 쌍의 (해밍 거리, 분리 여부)만 받는다. 삭제·자동 묶음은 제외한다."""
    from app.modules.feed.feed import record

    groups = defaultdict(list)
    for distance, split in decisions:
        if type(distance) is not int or not 0 <= distance <= 64 or type(split) is not bool:
            raise ValueError("사진 묶음 검토 형식을 확인해 주세요")
        groups[distance].append(split)
    for distance, pairs in groups.items():
        record(conn, user, "checked", tool="photo_group_review", post_id=str(UUID(str(post_id))),
               distance_band=str(distance), reviewed_pairs=len(pairs), split_pairs=sum(pairs))


@best_effort
def analyzed(conn, photo, start, gallery, consented, score):
    blur(score)
    with conn.begin_nested():
        params = dict(org=photo["org_id"], pid=str(photo["id"]), at=photo["created_at"])
        batch = conn.execute(text("""SELECT id,jsonb_array_length(detail->'photo_ids') AS n FROM events
            WHERE org_id=:org AND created_at=:at AND action='class_photo_uploaded' AND (detail->'photo_ids') ? :pid
        """), params).one_or_none()
        wait = max(0, round((start - photo["created_at"]).total_seconds() * 1000))
        detail = dict(tool="photo_analysis", photo_id=params["pid"], batch_id=batch.id if batch else None,
                      wait_ms=wait, training_band=band(sum(g["child_id"] in consented for g in gallery)),
                      trace_id=identifier(active_trace_id.get()))
        conn.execute(text("""INSERT INTO events(org_id,actor_type,action,detail)
            VALUES (:org,'agent','tool_called',CAST(:detail AS jsonb))"""), dict(params, detail=json.dumps(detail)))
        if batch:
            waits = conn.scalars(text("""SELECT (detail->>'wait_ms')::int FROM events
                WHERE org_id=:org AND created_at>=:at AND action='tool_called' AND detail->>'tool'='photo_analysis'
                  AND detail->>'batch_id'=:batch"""), dict(params, batch=str(batch.id))).all()
            if len(waits) == batch.n:
                log.info("batch_id=%s classroom_id=%s first_wait_ms=%d last_wait_ms=%d",
                         batch.id, photo["classroom_id"], min(waits), max(waits))


def decision(conn, photo, face, child_id):
    training = conn.scalar(text("""SELECT detail->>'training_band' FROM events
        WHERE org_id=:org AND created_at>=:at AND action='tool_called' AND detail->>'tool'='photo_analysis'
          AND detail->>'photo_id'=:pid ORDER BY id DESC LIMIT 1"""),
        dict(org=photo["org_id"], at=photo["created_at"], pid=str(photo["id"])))
    auto = face["decided_by"] is None and face["decision"] == "auto"
    return dict(training_band=training, reviewed=auto, corrected=auto and face["child_id"] != child_id)
