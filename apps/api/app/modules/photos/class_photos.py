"""교사의 정리·확인·승인을 같은 트랜잭션에서 기록하고, 허용된 사진은 원본으로 줘요."""

from contextlib import contextmanager
import json
import time
import logging
from datetime import UTC, datetime, timedelta
from math import isfinite
from uuid import UUID

from sqlalchemy import text

from agents.photos.audit import count as count_compared, preview as preview_only, reread as record_reread
from agents.photos.org_model import forget
from agents.photos.jev import photo_status
from agents.photos.quality import BLUR_THRESHOLD
from app.core import access_log, ai_runs, class_photos as rules, config, media, scope
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.users import teachers_of
from app.modules.notifications import notifications
from app.modules.feed.feed import record
from app.modules.orchestration import store
from app.modules.photos import audit, ports, review
from app.modules.photos.ports import context as context, lock_org

PHOTO_NOTICE_GAP = timedelta(minutes=10)  # 이 안에 연달아 보낸 반 사진은 알림 한 줄로 묶어요


def check_access(user, classroom_id, connection=None):
    if user.role not in ("teacher", "director"):
        raise ApiError(403, "FORBIDDEN_ROLE")
    scope.classroom_in_scope(user, classroom_id, connection=connection)


def checked(connection, user, photo_id, *, teacher=False, removed=False):
    row = connection.execute(text("""SELECT * FROM class_photos
        WHERE id=:id AND org_id=:org AND (:removed OR status<>'removed')"""),
        {"id": photo_id, "org": user.org_id, "removed": removed}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    if teacher or user.role != "parent":
        check_access(user, row["classroom_id"], connection)
    return dict(row)


def _validate_analysis(photo, children, consented, score, faces):
    if not isfinite(score) or score < 0:
        raise ValueError("사진 품질 점수를 확인해 주세요.")
    for face in faces:
        if (face["org_id"], face["photo_id"]) != (photo["org_id"], photo["id"]):
            raise PermissionError("다른 원 또는 사진의 얼굴이에요.")
        rules.check_child(face["child_id"], photo, children, consented)
        for candidate in face["candidates"]:
            rules.check_child(UUID(str(candidate["child_id"])), photo, children, consented)
        if (face["decision"] == "auto") != (face["child_id"] is not None):
            raise ValueError("얼굴 판정과 아이가 일치하지 않아요.")
        rules.kept(face)


def _active(connection, photo_id):
    return store.started_design(connection, "photo", photo_id) == "a"


def faces_of(connection, org_id, ids):
    return [dict(r) for r in connection.execute(text("""SELECT * FROM class_photo_faces
        WHERE org_id=:org AND photo_id=ANY(:ids) ORDER BY id"""), {"org": org_id, "ids": ids}).mappings()]


def ai_consented_children(connection, org_id):
    """같은 보호자가 현재 판의 두 항목에 모두 동의한 아이만 골라요."""
    from app.core.constants import CONSENT_VERSION

    return set(connection.scalars(text("""
        SELECT g.child_id FROM child_guardians g
        JOIN user_consents u ON (u.org_id,u.user_id)=(g.org_id,g.user_id)
        WHERE g.org_id=:org AND u.terms_version=:version AND u.item IN ('ai_processing','child_info')
        GROUP BY g.child_id,g.user_id HAVING count(DISTINCT u.item)=2
    """), {"org": org_id, "version": CONSENT_VERSION}))


def suggestion_consent(connection, org_id, classroom_id, photo_ids):
    faces = connection.execute(text("""SELECT photo_id,child_id,decided_by FROM class_photo_faces
        WHERE org_id=:org AND photo_id=ANY(:ids)"""), {"org": org_id, "ids": photo_ids}).mappings().all()
    return faces, photo_send_check(connection, org_id, classroom_id, photo_ids)


def create(user, classroom_id, taken_on, uploads):
    check_access(user, classroom_id)
    saved, photos = [], []
    try:
        with transaction() as connection:
            for data, metadata, _ in uploads:
                name = media.save(data, metadata)
                saved.append(name)
                photo = dict(connection.execute(text("""INSERT INTO class_photos
                    (org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256)
                    VALUES (:org,:class,:user,:day,:path,:media_type,:size_bytes,:sha256) RETURNING *"""),
                    {**metadata, "org": user.org_id, "class": classroom_id, "user": user.id,
                     "day": taken_on, "path": name}).mappings().one())
                if config.settings.agent_design == "a":
                    review.enqueue(connection, photo, user.id)
                photos.append(photo)
            record(connection, user, "class_photo_uploaded", photo_ids=[str(p["id"]) for p in photos])
    except Exception:
        for name in saved:
            media.remove(name)
        raise
    return [rules.photo_view(p) for p in photos]


# 정리하다 실패한 사진은 30분 동안 다른 사진의 차례에서 빼요. 같은 사진이 계속 실패하면 반 순번 맨 앞을 붙잡아
# 그 원의 다른 사진까지 멈추기 때문이에요. 그 사진 자신의 전달(주기 점검이 5분마다 다시 보냄)에서는 바로 다시 시도해요.
FAILED_SKIP_SECONDS = 30 * 60
EXPIRE_AFTER = "1 day"
_failed = {}
TURNS = 100  # 순번을 한 번에 뽑아 두는 장수


def _recent_failures(own):
    # 여러 사진을 동시에 정리하면 다른 스레드가 그사이 목록을 바꿔요. 복사본만 돌고, 이미 지워진 기록은 넘어가요.
    now, failures = time.monotonic(), _failed.copy()
    for key in [key for key, at in failures.items() if now - at > FAILED_SKIP_SECONDS]:
        failures.pop(key)
        _failed.pop(key, None)
    return [key for key in failures if key != str(own)]


def _candidates(connection, photo_id):
    # 끝난 사진도 순번에 넣어요. 대기 중인 사진만 세면 먼저 올린 반이 매번 1번이 돼요.
    # 순번은 반과 날짜마다 따로라, 기다리는 사진이 없는 반과 날짜는 세지 않아요. 지난 사진이 쌓여도 느려지지 않게요.
    # 순번은 한 번에 여러 장(TURNS) 뽑아 두고 앞에서부터 잡아 봐요. 동시에 정리하는 일꾼마다 앞 사진을 이미 잡고 있어서,
    # 잡힌 사진을 만날 때마다 순번을 다시 세면 일꾼이 늘수록 DB가 같은 계산을 되풀이해요.
    # 기다리는 반과 날짜는 먼저 한 번만 찾아 둬요(MATERIALIZED). 한 질의로 합치면 사진이 몰린 때의 통계로
    # 줄마다 끝난 사진을 훑는 실행 계획이 골라져서, 사진이 끝날수록 느려질 수 있어요.
    skipped = _recent_failures(photo_id)
    while True:
        turns = connection.scalars(text("""
            WITH waiting AS MATERIALIZED (
                SELECT DISTINCT classroom_id, taken_on FROM class_photos
                WHERE org_id=(SELECT org_id FROM class_photos WHERE id=:id) AND status='processing'
            ), ranked AS (
                SELECT id, status, created_at, row_number() OVER (
                    PARTITION BY classroom_id, taken_on ORDER BY created_at, id
                ) AS turn
                FROM class_photos
                WHERE org_id=(SELECT org_id FROM class_photos WHERE id=:id)
                  AND (classroom_id, taken_on) IN (SELECT classroom_id, taken_on FROM waiting)
            )
            SELECT id FROM ranked
            WHERE status='processing' AND id <> ALL(CAST(:skipped AS uuid[]))
            ORDER BY turn, created_at, id
            LIMIT :turns
        """), {"id": photo_id, "skipped": skipped, "turns": TURNS}).all()
        if not turns:
            return None
        for turn in turns:
            skipped.append(str(turn))  # 실패 목록(문자열)과 섞이면 psycopg가 배열을 못 만들어요
            with connection.begin_nested() as pick:
                photo = connection.execute(text("""SELECT * FROM class_photos WHERE id=:id AND status='processing'
                    FOR UPDATE SKIP LOCKED"""), {"id": turn}).mappings().one_or_none()
                # QA 초기화가 검출 도중에도 사진을 지울 수 있게 행 잠금만 먼저 풀어요.
                pick.rollback()
            # 사진별 잠금은 저장까지 유지해요. 행 잠금을 푼 사이 다른 실행이 끝냈을 수도 있어요.
            if photo is not None and connection.scalar(
                    text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0))"), {"key": f"photo:{turn}"}):
                if connection.scalar(text("SELECT 1 FROM class_photos WHERE id=:id AND status='processing'"), {"id": turn}):
                    yield photo


def run(photo_id):
    try:
        with transaction() as connection:
            # 선택한 사진의 잠금을 유지한 채 같은 연결에서 각 단계를 실행해요.
            @contextmanager
            def step():
                with connection.begin_nested():
                    yield connection

            for photo in _candidates(connection, photo_id):
                selected = photo["id"]
                _run(selected, step)
                # 동의 검사로 보류한 사진은 그대로 두고 같은 원의 다음 차례를 찾아요.
                if str(selected) in _failed or not connection.scalar(text(
                    "SELECT 1 FROM class_photos WHERE id=:id AND status='processing'"
                ), {"id": selected}):
                    return
    except Exception as error:
        logging.getLogger(__name__).error("사진 선택 실패 photo_id=%s error_type=%s", photo_id, type(error).__name__)


def _run(photo_id, transaction):
    # 사진마다 분석을 시작한 때예요. 올린 뒤 기다린 시간을 이 사진 기준으로 재요.
    start = datetime.now(UTC)
    try:
        with transaction() as connection:
            photo = connection.execute(text("SELECT * FROM class_photos WHERE id=:id"),
                                       {"id": photo_id}).mappings().one_or_none()
            if photo is None or photo["status"] != "processing":
                return
            digest, original_org = photo["sha256"], photo["org_id"]
            active = _active(connection, photo_id)
            if active:
                _, _, check = ports.consent(connection, photo["org_id"])
                if not check(photo).ai_allowed:
                    return
        # 얼굴 찾기(가장 무거운 일)는 원 잠금 밖에서 해요. 20장을 정리하는 동안에도 같은 원의 아이 지정·사진 보내기가 기다리지 않아요.
        data = media.path(photo["storage_path"]).read_bytes()
        detected = rules.detect(data)
        checked = _photo_status(photo, data, detected, transaction)
        if checked is None:
            return
        status, before = checked
        with transaction() as connection:
            org = photo["org_id"]
            lock_org(connection, org)
            # 그새 지워졌거나(QA 초기화) 다른 실행이 먼저 끝냈으면 그대로 둬요
            photo = connection.execute(text("SELECT * FROM class_photos WHERE id=:id FOR UPDATE"),
                                       {"id": photo_id}).mappings().one_or_none()
            if photo is None or photo["status"] != "processing":
                return
            if active:
                children, consented, check = ports.consent(connection, org)
                if photo["org_id"] != original_org or photo["sha256"] != digest or not check(photo).ai_allowed:
                    return
            else:
                children, consented = context(connection, org)
            gallery, compared = before["gallery"], before["compared"]
            # 기준 얼굴은 고치지 않고 넣고 지우기만 해서, 번호가 같으면 내용도 같아요. 앞에서 판정한 뒤로 사진·명단·동의·기준 얼굴이
            # 하나도 안 바뀌었으면 그 판정을 그대로 저장하고, 하나라도 바뀌었으면 지금 것으로 다시 판정해요.
            ids = connection.scalars(text("SELECT id FROM face_gallery WHERE org_id=:org ORDER BY id"), {"org": org}).all()
            if (dict(photo), children, consented, ids) == (
                    before["photo"], before["children"], before["consented"], [row["id"] for row in gallery]):
                score, faces = before["result"]
                count_compared(compared)
            else:
                gallery = connection.execute(text("SELECT * FROM face_gallery WHERE org_id=:org ORDER BY id"),
                                             {"org": org}).mappings().all()
                score, faces = rules.analyze(photo, None, gallery, children, consented, detected=detected)
            audit.analyzed(connection, photo, start, gallery, consented, score, faces)
            if active:
                _validate_analysis(photo, children, consented, score, faces)
            if faces:
                connection.execute(text("""INSERT INTO class_photo_faces
                    (id,org_id,photo_id,box,det,embedding,decision,candidates,child_id)
                    VALUES (:id,:org_id,:photo_id,CAST(:box AS jsonb),:det,:embedding,:decision,CAST(:candidates AS jsonb),:child_id)
                """), [{**face, "box": json.dumps(face["box"]), "candidates": json.dumps(face["candidates"])} for face in faces])
            # 추가 흐림 판정은 기본 점수로 통과한 사진만 더 걸러요.
            update = text("""UPDATE class_photos SET blur_score=:score,
                status=CASE WHEN :blurry THEN 'blurry' ELSE :status END WHERE id=:id""")
            connection.execute(update.bindparams(blurry=status == "blurry"),
                               {"score": score, "status": "blurry" if score < BLUR_THRESHOLD else "ready", "id": photo_id})
            if active:
                review.finish(connection, photo, photo["uploaded_by"])
    except Exception as error:
        # processing을 유지해 주기 점검이 다시 전달할 수 있어요. 실패한 정리는 공개하지 않아요.
        _failed[str(photo_id)] = time.monotonic()
        logging.getLogger(__name__).error("사진 정리 실패 photo_id=%s error_type=%s", photo_id, type(error).__name__)
        audit.failed(photo_id, error)


def pending():
    """5분 뒤부터 재전달한다. 하루가 지난 사진은 A에서만 실패 후 하루 간격으로 다시 시도한다."""
    limit = 100
    query = audit.pending_photos(limit)
    checks, ids = {}, []
    with transaction() as connection, connection.execute(query) as rows:
        for photo in rows.mappings():
            # shortcut: 배정 일괄 조회가 생기면 사진별 시작 경로 확인을 대체한다.
            if _active(connection, photo["id"]):
                org = photo["org_id"]
                if org not in checks:
                    _, _, checks[org] = ports.consent(connection, org)
                if not checks[org](photo).ai_allowed:
                    continue
            elif photo["late"]:
                continue
            ids.append(photo["id"])
            if len(ids) == limit:
                break
    return ids


def expire_failed():
    """하루 넘게 정리하지 못한 사진을 실패로 닫고 반별로 한 번씩 알려요.

    A는 하루가 지난 사진도 다시 시도해요. 동의가 늦게 온 사진도 한 번은 정리해 보게, 처음 실패한 지 하루가 지나야 닫아요.
    legacy는 동의를 기다리지 않고 하루가 지나면 다시 시도하지도 않아서, 올린 지 하루면 닫아요."""
    query = text("""SELECT id,org_id,classroom_id,uploaded_by,taken_on, EXISTS (
            SELECT FROM events e WHERE e.org_id=p.org_id AND e.created_at <= now()-CAST(:expire_after AS interval)
              AND e.action='tool_failed' AND e.detail->>'tool'='photo_analysis' AND e.detail->>'photo_id'=p.id::text) AS tried
        FROM class_photos p WHERE status='processing' AND created_at <= now()-CAST(:expire_after AS interval)
        ORDER BY created_at,id""")
    checks, candidates = {}, []
    with transaction() as connection:
        for photo in connection.execute(query, {"expire_after": EXPIRE_AFTER}).mappings():
            if _active(connection, photo["id"]):
                if not photo["tried"]:
                    continue
                org = photo["org_id"]
                if org not in checks:
                    _, _, checks[org] = ports.consent(connection, org)
                if not checks[org](photo).ai_allowed:
                    continue
            candidates.append(dict(photo))
            if len(candidates) >= 100:
                break
    changed = []
    by_org = {}
    for photo in candidates:
        by_org.setdefault(photo["org_id"], []).append(photo)
    for org_id, photos in by_org.items():
        done = []
        try:
            with transaction() as connection:
                lock_org(connection, org_id)
                groups = {}
                for candidate in photos:
                    key = f"photo:{candidate['id']}"
                    if not connection.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0))"), {"key": key}):
                        continue
                    photo = connection.execute(text("""SELECT * FROM class_photos WHERE id=:id AND org_id=:org
                        AND status='processing' FOR UPDATE SKIP LOCKED"""),
                        {"id": candidate["id"], "org": org_id}).mappings().one_or_none()
                    if photo is None:
                        continue
                    photo = dict(photo)
                    connection.execute(text("UPDATE class_photos SET status='failed' WHERE id=:id"), {"id": photo["id"]})
                    done.append(photo["id"])
                    groups.setdefault((photo["classroom_id"], photo["taken_on"]), []).append(photo)
                    if _active(connection, photo["id"]):
                        try:
                            with connection.begin_nested():
                                review.finish(connection, photo, photo["uploaded_by"])
                        except Exception as error:
                            logging.getLogger(__name__).error(
                                "만료 사진 검토 실패 photo_id=%s error_type=%s", photo["id"], type(error).__name__)
                for (classroom_id, taken_on), group in groups.items():
                    event = connection.execute(text("""INSERT INTO events(org_id,actor_type,actor_id,action,detail)
                        VALUES (:org,'system',NULL,'class_photo_failed',CAST(:detail AS jsonb)) RETURNING *"""),
                        {"org": org_id, "detail": json.dumps({"photo_ids": [str(p["id"]) for p in group],
                         "classroom_id": str(classroom_id), "taken_on": taken_on.isoformat(), "reason": "expired"})}).mappings().one()
                    recipients = rules.classroom_teacher_ids(classroom_id, teachers_of(org_id, connection=connection))
                    if not recipients:
                        director = connection.scalar(text("SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1"), {"org": org_id})
                        recipients = {director} if director else set()
                    body = f"{taken_on.month}월 {taken_on.day}일 사진 {len(group)}장을 정리하지 못했어요. 사진을 다시 올려 주세요."
                    for recipient in recipients:
                        notifications.enqueue(connection, dict(event, card_id=None), None, recipient, "class_photo_failed", body)
            changed.extend(done)
            for photo_id in done:
                _failed.pop(str(photo_id), None)
        except Exception as error:
            logging.getLogger(__name__).error("사진 만료 실패 org_id=%s error_type=%s", org_id, type(error).__name__)
    return changed


def _photo_status(photo, data, detected, transaction):
    photo_id = photo["id"]
    org = photo["org_id"]
    # 전송 여부를 먼저 판단해요. 원 잠금 안에서는 그동안 동의나 갤러리가 바뀌었는지 보고, 바뀌었으면 다시 판정해요.
    with transaction() as connection:
        if not connection.scalar(text("""SELECT 1 FROM class_photos
            WHERE id=:id AND org_id=:org AND sha256=:sha AND status='processing'"""),
                                 {"id": photo_id, "org": org, "sha": photo["sha256"]}):
            return None
        children, consented = context(connection, org)
        gallery = connection.execute(text("SELECT * FROM face_gallery WHERE org_id=:org ORDER BY id"),
                                     {"org": org}).mappings().all()
        ai_children = ai_consented_children(connection, org)
    with preview_only() as compared:
        result = rules.analyze(photo, None, gallery, children, consented, detected=detected)
    before = dict(photo=dict(photo), children=children, consented=consented, gallery=gallery, result=result, compared=compared)
    # 업로드 직후라 교사가 확인한 얼굴이나 '아이 없음' 결정은 없어요.
    allowed = rules.photo_send_check(photo["classroom_id"], children, consented, ai_children,
                                     {row["child_id"] for row in gallery}, teachers=(), empty_by={})
    with ai_runs.ai_run("class_photo", "blur", org_id=org, target_type="class_photo", target_id=photo_id):
        return photo_status(data, detected[0], allow_jev=allowed(photo_id, result[1])), before


def sent_note_cover_ids(connection, org_id, classroom_id, taken_on):
    """이미 보낸 알림장의 대표 사진(cover_photo_id)으로 쓰인 반 사진 ID 집합이에요."""
    return set(connection.scalars(text("""
        SELECT DISTINCT item->>'cover_photo_id'
        FROM daily_notes n
        JOIN daily_note_inputs i ON (i.id,i.org_id,i.note_date)=(n.input_id,n.org_id,n.note_date),
             jsonb_array_elements(i.activity_items) AS item
        WHERE n.org_id=:org AND n.status='sent'
          AND i.classroom_id=:class AND i.note_date=:day
          AND item ? 'cover_photo_id' AND item->>'cover_photo_id' IS NOT NULL
    """), {"org": org_id, "class": classroom_id, "day": taken_on}).all())


def initial_sent_audience(connection, org_id, photo_id):
    """처음 보낼 때 기록한 받는 아이 목록을 events에서 읽어요. 기록이 없는 옛 사진이면 None."""
    row = connection.execute(text("""
        SELECT detail->'sent_audiences'->:pid AS audience
        FROM events
        WHERE org_id=:org AND action='class_photo_published'
          AND detail ? 'sent_audiences' AND (detail->'sent_audiences') ? :pid
        ORDER BY id ASC LIMIT 1
    """), {"org": org_id, "pid": str(photo_id)}).mappings().one_or_none()
    if row is None or not isinstance(row["audience"], list):
        return None
    return [UUID(str(cid)) for cid in row["audience"]]


def remaining_copies(connection, photo, user_id):
    """같은 파일(sha256)이 이미 올라간 소식 글과 그 사진이 들어간 성장 영상을 찾아요.
    교사에게 권한이 없는 반 소식 글 번호나 성장 영상 번호는 내보내지 않고 개수만 알려 줘요."""
    rows = connection.execute(text("""
        SELECT p.id AS post_id, p.lane, p.created_at, p.author_id, p.status, p.deleted_at, f.id AS feed_photo_id
        FROM feed_photos f
        JOIN feed_posts p ON (p.id,p.org_id)=(f.post_id,f.org_id)
        WHERE f.org_id=:org AND f.sha256=:sha
        ORDER BY p.created_at DESC, p.id DESC
    """), {"org": photo["org_id"], "sha": photo["sha256"]}).mappings().all()
    org_posts, seen_org, class_posts, feed_photo_ids = [], set(), set(), []
    for row in rows:
        feed_photo_ids.append(row["feed_photo_id"])
        if row["deleted_at"] is not None or row["status"] != "published":
            continue
        if row["lane"] == "org":
            if row["post_id"] not in seen_org:
                seen_org.add(row["post_id"])
                org_posts.append({
                    "post_id": row["post_id"],
                    "lane": "org",
                    "created_at": row["created_at"],
                    "can_delete": row["author_id"] == user_id,
                })
        elif row["lane"] == "class":
            class_posts.add(row["post_id"])
    gv_count = 0
    if feed_photo_ids:
        gv_count = connection.scalar(text("""
            SELECT count(*) FROM growth_videos
            WHERE org_id=:org AND status IN ('queued','running','done')
              AND photo_ids && CAST(:ids AS uuid[])
        """), {"org": photo["org_id"], "ids": feed_photo_ids}) or 0
    return {
        "org_posts": org_posts,
        "class_post_count": len(class_posts),
        "growth_video_count": int(gv_count),
    }


def day(user, classroom_id, taken_on):
    check_access(user, classroom_id)
    with transaction() as connection:
        rows = [dict(r) for r in connection.execute(text("""SELECT * FROM class_photos
            WHERE org_id=:org AND classroom_id=:class AND taken_on=:day AND status<>'removed' ORDER BY created_at,id"""),
            {"org": user.org_id, "class": classroom_id, "day": taken_on}).mappings()]
        ids = [p["id"] for p in rows]
        return rules.day_view(
            rows,
            faces_of(connection, user.org_id, ids),
            empty_by(connection, user.org_id, ids),
            sent_note_ids=sent_note_cover_ids(connection, user.org_id, classroom_id, taken_on),
        )


def reread(user, photo_id, face_id, child_id):
    """특징값을 남기지 않은 얼굴이면 사진에서 그 얼굴만 다시 읽어요. 무거운 일이라 원 잠금 밖에서 해요."""
    with transaction() as connection:
        photo = checked(connection, user, photo_id, teacher=True)
        if _active(connection, photo_id):
            children, consented, check = ports.consent(connection, user.org_id)
            rules.check_child(child_id, photo, children, consented)
            if not check(photo).ai_allowed:
                raise ApiError(403, "CONSENT_REQUIRED")
        face = next((f for f in faces_of(connection, user.org_id, [photo_id]) if f["id"] == face_id), None)
    if face is None or face["embedding"] is not None or rules.erased(face):
        record_reread(skip="missing" if face is None else "erased" if rules.erased(face) else "existing")
        return None
    try:
        return rules.face_embedding(media.path(photo["storage_path"]).read_bytes(), face["box"])
    except OSError:
        record_reread(skip="unreadable")
        return None


def assign(user, photo_id, face_id, child_id):
    fresh = reread(user, photo_id, face_id, child_id) if child_id is not None else None
    with transaction() as connection:
        lock_org(connection, user.org_id)
        photo = checked(connection, user, photo_id, teacher=True)
        active = _active(connection, photo_id)
        if active:
            children, consented, check = ports.consent(connection, user.org_id)
            if child_id is not None and not check(photo).ai_allowed:
                raise ApiError(403, "CONSENT_REQUIRED")
        else:
            children, consented = context(connection, user.org_id)
        rules.check_child(child_id, photo, children, consented)
        rows = faces_of(connection, user.org_id, [photo_id])
        face = next((f for f in rows if f["id"] == face_id), None)
        if face is None:
            raise ApiError(404, "NOT_FOUND")
        # 아이를 정하면 그 얼굴의 특징값을 남기고, 정한 것을 풀면 지워요.
        embedding = (face["embedding"] or fresh) if child_id is not None else None
        if rules.erased(face) or (child_id is not None and embedding is None):
            raise ApiError(409, "INVALID_TRANSITION", problem="얼굴 자료가 지워졌어요. 사진을 다시 올려 주세요.")
        if child_id is not None and any(f["id"] != face_id and f["child_id"] == child_id for f in rows):
            raise ApiError(409, "INVALID_TRANSITION", problem="이 사진에 이미 붙은 아이예요.")
        if active and face["decided_by"] is not None and face["child_id"] == child_id:
            current_faces = ports.face_metadata(connection, user.org_id, [photo_id])[photo_id]
            sent_count = len(photo["sent_audience"]) if photo["status"] == "published" and photo.get("sent_audience") is not None else None
            return {
                "photo_id": photo_id,
                "face_id": face_id,
                "child_id": child_id,
                "sent_audience_count": sent_count,
                "has_unsettled_faces": rules.has_unsettled_faces(current_faces),
                "sent_in_note": str(photo_id) in sent_note_cover_ids(connection, user.org_id, photo["classroom_id"], photo["taken_on"]),
                "remaining_copies": remaining_copies(connection, photo, user.id),
            }
        connection.execute(text("DELETE FROM face_gallery WHERE org_id=:org AND source_face_id=:id"),
                           {"org": user.org_id, "id": face_id})
        connection.execute(text("""UPDATE class_photo_faces SET child_id=:child,decision=:decision,candidates='[]',
            embedding=:embedding,decided_by=:user,decided_at=now() WHERE id=:id AND org_id=:org"""),
            {"child": child_id, "decision": "auto" if child_id else "unknown", "embedding": embedding,
             "user": user.id, "id": face_id, "org": user.org_id})
        if child_id is not None:
            connection.execute(text("""INSERT INTO face_gallery(org_id,child_id,embedding,source,source_face_id)
                VALUES (:org,:child,:embedding,'confirmed',:face)"""),
                {"org": user.org_id, "child": child_id, "embedding": embedding, "face": face_id})
        updated_faces = ports.face_metadata(connection, user.org_id, [photo_id])[photo_id]
        unsettled = rules.has_unsettled_faces(updated_faces)
        sent_count = None
        if photo["status"] == "published":  # 보낸 뒤 선생님이 얼굴을 고치면 그 사진만 받는 아이를 다시 정해요.
            initial_audience = initial_sent_audience(connection, user.org_id, photo_id) if unsettled else None
            new_audience = rules.update_sent_audience(
                photo, updated_faces, children,
                before_child_id=face["child_id"], added_child_id=child_id,
                initial_sent_audience=initial_audience,
            )
            connection.execute(text("UPDATE class_photos SET sent_audience=CAST(:audience AS uuid[]) WHERE id=:id AND org_id=:org"),
                {"audience": new_audience, "id": photo_id, "org": user.org_id})
            sent_count = len(new_audience) if new_audience is not None else None
        event = record(connection, user, "class_photo_face_decided", photo_id=str(photo_id), face_id=str(face_id),
                       **audit.decision(connection, photo, face, child_id),
                       before=str(face["child_id"]) if face["child_id"] else None, child_id=str(child_id) if child_id else None)
        if active:
            review.finish(connection, photo, user.id, event["id"] + 1)
        in_note = str(photo_id) in sent_note_cover_ids(connection, user.org_id, photo["classroom_id"], photo["taken_on"])
        copies = remaining_copies(connection, photo, user.id)
    forget(user.org_id)
    return {
        "photo_id": photo_id,
        "face_id": face_id,
        "child_id": child_id,
        "sent_audience_count": sent_count,
        "has_unsettled_faces": unsettled,
        "sent_in_note": in_note,
        "remaining_copies": copies,
    }


def confirm_no_children(user, photo_id, confirmed):
    with transaction() as connection:
        lock_org(connection, user.org_id)
        photo = checked(connection, user, photo_id, teacher=True)
        rules.check_no_children(photo, faces_of(connection, user.org_id, [photo_id]))
        record(connection, user, "class_photo_face_decided", photo_id=str(photo_id), no_children=confirmed)


def set_children(user, photo_id, child_ids):
    with transaction() as connection:
        lock_org(connection, user.org_id)
        photo = checked(connection, user, photo_id, teacher=True)
        rows = faces_of(connection, user.org_id, [photo_id])
        rules.check_children_tag(photo, rows)
        children, consented = context(connection, user.org_id)
        for child_id in child_ids:
            rules.check_child(child_id, photo, children, consented)
        connection.execute(text("DELETE FROM class_photo_faces WHERE org_id=:org AND id=ANY(:ids)"),
                           {"org": user.org_id, "ids": [f["id"] for f in rows if rules.picked_by_teacher(f)]})
        now = datetime.now(UTC)
        connection.execute(text("""UPDATE class_photo_faces SET decided_by=:user,decided_at=:at
            WHERE org_id=:org AND id=ANY(:ids)"""), {"org": user.org_id, "ids": rules.faces_to_settle(rows, child_ids),
                                                     "user": user.id if child_ids else None, "at": now if child_ids else None})
        for face in rules.teacher_tags(photo, child_ids, user.id, now):
            connection.execute(text("""INSERT INTO class_photo_faces
                (id,org_id,photo_id,box,det,embedding,decision,candidates,child_id,decided_by,decided_at)
                VALUES (:id,:org_id,:photo_id,CAST(:box AS jsonb),:det,NULL,:decision,'[]',:child_id,:decided_by,:decided_at)
            """), {**face, "box": json.dumps(face["box"])})
        # 아이를 고르거나 떼면 예전 '아이 없음' 답은 끝나요. 떼도 그 답으로 돌아가지 않고 '확인 안 됨'이에요.
        record(connection, user, "class_photo_face_decided", photo_id=str(photo_id), no_children=False,
               child_ids=[str(c) for c in dict.fromkeys(child_ids)])


def photo_send_check(connection, org_id, classroom_id, photo_ids):
    children, face_consented = context(connection, org_id)
    ai_children = ai_consented_children(connection, org_id)
    gallery = set(connection.scalars(text("SELECT DISTINCT child_id FROM face_gallery WHERE org_id=:org"),
                                     {"org": org_id}))
    return rules.photo_send_check(classroom_id, children, face_consented, ai_children, gallery,
                                  teachers_of(org_id, connection=connection), empty_by(connection, org_id, photo_ids))


def empty_by(connection, org_id, photo_ids):
    """'아이 없음'으로 답한 사진과 답한 사람이에요. 먼저 최신 결정을 고른 뒤 취소 여부를 봐야 이전 확인이 되살아나지 않아요."""
    rows = connection.execute(text("""
        SELECT DISTINCT ON (detail->>'photo_id') detail->>'photo_id', detail->'no_children', actor_id
        FROM events WHERE org_id=:org AND action='class_photo_face_decided' AND actor_type='user'
          AND actor_id IS NOT NULL AND detail ? 'no_children' AND detail->>'photo_id'=ANY(:ids)
        ORDER BY detail->>'photo_id', id DESC
    """), {"org": org_id, "ids": [str(key) for key in photo_ids]})
    return {key: actor for key, confirmed, actor in rows if confirmed is True}


def publish(user, classroom_id, taken_on, photo_ids):
    check_access(user, classroom_id)
    with transaction() as connection:
        lock_org(connection, user.org_id)
        faces = ports.face_metadata(connection, user.org_id, photo_ids)
        family, hidden = ports.family(connection, user.org_id)
        photos = []
        for photo_id in photo_ids:
            photo = checked(connection, user, photo_id, teacher=True)
            if photo["classroom_id"] != classroom_id or photo["taken_on"] != taken_on:
                raise ApiError(404, "NOT_FOUND")
            photos.append(photo)
        children, face_consented = context(connection, user.org_id)
        gallery = set(connection.scalars(text("SELECT DISTINCT child_id FROM face_gallery WHERE org_id=:org"),
                                         {"org": user.org_id}))
        rules.check_publish_faces(photos, faces_of(connection, user.org_id, photo_ids), children,
                                  face_consented, gallery, teachers_of(user.org_id, connection=connection))
        for photo in photos:
            rows = faces[photo["id"]]
            if photo["status"] in ("processing", "failed") or rules.nobody_left(rows, hidden(photo, rows)):
                raise ApiError(409, "INVALID_TRANSITION")
        # 받는 아이는 보낼 때 정해 두고(sent_audience), 볼 때는 그 값만 읽어요. 이미 보낸 사진은 다시 정하지 않아요.
        sent = [dict(p, status="published", sent_audience=rules.decide_audience(p, faces[p["id"]], family))
                for p in photos if p["status"] != "published"]
        for photo in sent:
            connection.execute(text("""UPDATE class_photos SET status='published',published_by=:user,published_at=now(),
                sent_audience=CAST(:audience AS uuid[]) WHERE org_id=:org AND id=:id AND status<>'published'"""),
                {"user": user.id, "org": user.org_id, "id": photo["id"], "audience": photo["sent_audience"]})
        sent_audiences = {
            str(photo["id"]): ([str(c) for c in photo["sent_audience"]] if photo["sent_audience"] is not None else None)
            for photo in sent
        }
        event = record(
            connection, user, "class_photo_published",
            photo_ids=[str(p) for p in photo_ids],
            **({"sent_audiences": sent_audiences} if sent_audiences else {}),
        )
        # 새로 공개한 사진만, 받을 수 있는 집에 아이마다 알려요. 숨긴 아이 집에는 가지 않아요.
        # 10분 안에 연달아 보낸 사진은 한 줄로 묶고, 그 뒤에 보낸 사진은 같은 날이어도 새로 알려요.
        for photo in sent:
            for guardian, child in sorted(rules.receivers(photo, faces[photo["id"]], family,
                                                          hidden(photo, faces[photo["id"]])), key=str):
                day_key = f"class_photo_published:{guardian}:{child}:{taken_on}"
                if connection.scalar(text("""SELECT 1 FROM notifications WHERE org_id=:org AND recipient_id=:guardian
                    AND kind='class_photo_published' AND left(dedupe_key,length(:key))=:key AND created_at>:since LIMIT 1"""),
                        {"org": user.org_id, "guardian": guardian, "key": day_key,
                         "since": event["created_at"] - PHOTO_NOTICE_GAP}):
                    continue
                notifications.enqueue(connection, dict(event, card_id=None), None, guardian, "class_photo_published",
                                      dedupe_key=f"{day_key}:{event['id']}", subject_id=child, subject_type="child")
    return {"photo_ids": photo_ids}


def remove(user, photo_id):
    """사진 한 장을 모든 집과 교사 목록에서 내려요. 두 번 눌러도 이력은 한 줄이에요. 파일은 media_sweep이 지워요."""
    with transaction() as connection:
        lock_org(connection, user.org_id)
        photo = checked(connection, user, photo_id, teacher=True, removed=True)
        if photo["status"] == "removed":
            return
        connection.execute(text("UPDATE class_photos SET status='removed' WHERE id=:id AND org_id=:org"),
                           {"id": photo_id, "org": user.org_id})
        record(connection, user, "photo_scope_changed", photo_id=str(photo_id), removed=True, before=photo["status"])
        # 같이 올린 사진들이 이 사진의 정리만 기다리고 있었으면 여기서 검토를 이어 가요.
        if photo["status"] == "processing" and review.batch_ready(connection, photo):
            review.finish(connection, photo, user.id)


def parent_list(user):
    with transaction() as connection:
        rows = [dict(r) for r in connection.execute(text("""SELECT * FROM class_photos
            WHERE org_id=:org AND status='published' ORDER BY taken_on DESC,created_at DESC,id"""),
            {"org": user.org_id}).mappings()]
        faces = ports.face_metadata(connection, user.org_id, [p["id"] for p in rows])
        children, hidden = ports.family(connection, user.org_id)
        items = []
        for p in rows:
            mine = rules.received_children(user, p, faces[p["id"]], children, hidden(p, faces[p["id"]]))
            if mine:
                items.append(rules.photo_view(p, parent=True, child_ids=mine))
        return {"items": items}


def file(user, photo_id):
    with transaction() as connection:
        photo = checked(connection, user, photo_id)
        access_log.mark(result="denied")
        rows = ports.face_metadata(connection, user.org_id, [photo_id])[photo_id]
        children, hidden_of = ports.family(connection, user.org_id)
        # 발송한 알림장의 표지로도 동의를 철회한 아이의 집은 다시 열 수 없다. 같이 찍힌 다른 아이의 집은 그대로 연다.
        hidden = hidden_of(photo, rows) if user.role == "parent" else set()
        if not config.settings.optional_features or (
                user.role == "parent" and not rules.can_receive(user, photo, rows, children, hidden)):
            input_id = connection.scalar(text("""
                SELECT i.id FROM daily_notes n JOIN daily_note_inputs i
                  ON (i.id,i.org_id,i.note_date)=(n.input_id,n.org_id,n.note_date)
                LEFT JOIN child_guardians g ON (g.child_id,g.org_id)=(n.child_id,n.org_id)
                WHERE n.org_id=:org AND n.status='sent' AND (:staff OR g.user_id=:user)
                  AND n.child_id<>ALL(CAST(:hidden AS uuid[])) AND i.classroom_id=:class AND i.note_date=:day
                  AND (CAST(:audience AS uuid[]) IS NULL OR n.child_id=ANY(CAST(:audience AS uuid[])))
                  AND i.activity_items @> CAST(:cover AS jsonb)"""),
                {"org": user.org_id, "user": user.id, "staff": user.role != "parent",
                 "class": photo["classroom_id"], "day": photo["taken_on"], "hidden": list(hidden),
                 "audience": None if (shown := rules.audience(photo, rows, children, hidden)) is None else list(shown),
                 "cover": json.dumps([{"cover_photo_id": str(photo_id)}])})
            if not input_id or (user.role == "parent" and photo["status"] in ("processing", "failed")
                                and store.started_design(connection, "daily_note", input_id) == "a"):
                raise ApiError(404, "NOT_FOUND")
        return photo
