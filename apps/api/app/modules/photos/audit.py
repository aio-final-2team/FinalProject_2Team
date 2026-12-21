"""반 사진 분석·검토와 업로드 집계. 업무 동의와 전송 권한은 바꾸지 않는다."""

import json
import logging
from collections import defaultdict
from functools import wraps
from inspect import signature
from uuid import UUID

from sqlalchemy import text
from app.core.pii_fields import event_query, event_write, event_params

from agents.photos.decide import TOP_K
from agents.photos.quality import BLUR_THRESHOLD
from app.core.log_policy import best_effort, identifier, write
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
def analyzed(conn, photo, start, gallery, consented, score, faces):
    blur(score)
    with conn.begin_nested():
        params = dict(org=photo["org_id"], pid=str(photo["id"]), at=photo["created_at"])
        batch = next(((key, len(d['photo_ids'])) for key, d in conn.execute(event_query("""
            SELECT id,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
            WHERE org_id=:org AND created_at=:at AND action='class_photo_uploaded'
        """), params) if params['pid'] in d.get('photo_ids', [])), None)
        wait = max(0, round((start - photo["created_at"]).total_seconds() * 1000))
        detail = dict(tool="photo_analysis", photo_id=params["pid"], batch_id=batch[0] if batch else None,
                      bands={str(f["id"]): f["bands"] for f in faces if f.get("bands")},
                      wait_ms=wait, training_band=band(sum(g["child_id"] in consented for g in gallery)),
                      trace_id=identifier(active_trace_id.get()))
        event_write(conn, """INSERT INTO events(org_id,actor_type,action,detail,secure_detail)
            VALUES (:org,'agent','tool_called',CAST(:detail AS jsonb),:secure_detail)""", dict(params, detail=json.dumps(detail)))
        if batch:
            waits = [d['wait_ms'] for d in conn.scalars(event_query("""
                SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
                WHERE org_id=:org AND created_at>=:at AND action='tool_called' AND detail->>'tool'='photo_analysis'
                  AND detail->>'batch_id'=:batch"""), dict(params, batch=str(batch[0])))]
            if len(waits) == batch[1]:
                log.info("batch_id=%s classroom_id=%s first_wait_ms=%d last_wait_ms=%d",
                         batch[0], photo["classroom_id"], min(waits), max(waits))



@best_effort
def _analysis(conn, photo):
    with conn.begin_nested():
        return conn.scalar(event_query("""SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
            WHERE org_id=:org AND created_at>=:at AND action='tool_called' AND detail->>'tool'='photo_analysis'
              AND detail->>'photo_id'=:pid ORDER BY id DESC LIMIT 1"""),
            dict(org=photo["org_id"], at=photo["created_at"], pid=str(photo["id"])))


def _candidates(items):
    rows = []
    for item in items[:TOP_K] if isinstance(items, list) else ():
        if not isinstance(item, dict) or type(item.get("percent")) is not int or not 0 <= item["percent"] <= 100:
            continue
        try:
            key = str(UUID(str(item.get("child_id"))))
        except ValueError:
            continue
        rows.append(dict(child_id=key, percent=item["percent"]))
    return rows


def decision(conn, photo, face, child_id):
    first = face["decided_by"] is None
    analysis = (_analysis(conn, photo) or {}) if first else {}
    scores = analysis.get("bands")
    bands = scores.get(str(face["id"])) if isinstance(scores, dict) else None
    if not isinstance(bands, dict):
        bands = {}
    top = _candidates(face["candidates"]) if first else []
    rank = next((i for i, c in enumerate(top, 1) if c["child_id"] == str(child_id)), None)
    auto = first and face["decision"] == "auto"
    return dict(training_band=analysis.get("training_band"), reviewed=auto, corrected=auto and face["child_id"] != child_id,
                top_k=top, offered_count=len(top), selected_rank=rank, outside=first and child_id is not None and rank is None,
                probability_band=bands.get("probability_band"), cosine_band=bands.get("cosine_band"))


@best_effort
def failed(photo_id, error):
    """분석 트랜잭션이 취소된 뒤 아직 처리 중인 사진에만 기록한다."""
    detail = dict(tool="photo_analysis", photo_id=str(photo_id), error_type=identifier(type(error).__name__),
                  trace_id=identifier(active_trace_id.get()))
    write("""INSERT INTO events(org_id,actor_type,action,detail,secure_detail)
        SELECT org_id,'system','tool_failed',CAST(:detail AS jsonb),:secure_detail FROM class_photos
        WHERE id=:id AND status='processing' RETURNING id""", event_params(dict(id=photo_id, detail=json.dumps(detail))))


def pending_photos(limit):
    """기존 하루 이내 사진이 먼저다. 장기 대기 건은 최근 하루 실패가 없는 경우만 다시 검토한다."""
    return text("""SELECT id,org_id,classroom_id,uploaded_by,created_at <= now()-interval '1 day' AS late
        FROM class_photos p WHERE status='processing' AND created_at < now()-interval '5 minutes'
          AND (created_at > now()-interval '1 day' OR NOT EXISTS (
            SELECT FROM events e WHERE e.org_id=p.org_id AND e.created_at > now()-interval '1 day'
              AND e.action='tool_failed' AND e.detail->>'tool'='photo_analysis' AND e.detail->>'photo_id'=p.id::text))
        ORDER BY late,created_at,id""").execution_options(yield_per=limit)
