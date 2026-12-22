"""교사의 정리·확인·승인을 같은 트랜잭션에서 기록하고, 허용된 사진은 원본으로 줘요."""

from contextlib import contextmanager
import json
import time
import logging
from math import isfinite
from uuid import UUID

from sqlalchemy import text

from agents.photos.org_model import forget
from agents.photos.jev import photo_status
from agents.photos.quality import BLUR_THRESHOLD
from app.core import class_photos as rules, config, media, scope
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.users import teachers_of
from app.modules.notifications import notifications
from app.modules.feed.feed import record
from app.modules.orchestration import store
from app.modules.photos import ports, review
from app.modules.photos.ports import context as context, lock_org


def check_access(user, classroom_id):
    if user.role not in ("teacher", "director"):
        raise ApiError(403, "FORBIDDEN_ROLE")
    scope.classroom_in_scope(user, classroom_id)


def checked(connection, user, photo_id, *, teacher=False):
    row = connection.execute(text("SELECT * FROM class_photos WHERE id=:id AND org_id=:org AND status<>'removed'"),
                             {"id": photo_id, "org": user.org_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    if teacher or user.role != "parent":
        check_access(user, row["classroom_id"])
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


def _recent_failures(own):
    # 여러 사진을 동시에 정리하면 다른 스레드가 그사이 목록을 바꿔요. 복사본만 돌고, 이미 지워진 기록은 넘어가요.
    now, failures = time.monotonic(), _failed.copy()
    for key in [key for key, at in failures.items() if now - at > FAILED_SKIP_SECONDS]:
        failures.pop(key)
        _failed.pop(key, None)
    return [key for key in failures if key != str(own)]


def _candidates(connection, photo_id):
    # 끝난 사진도 순번에 넣어요. 대기 중인 사진만 세면 먼저 올린 반이 매번 1번이 돼요.
    skipped = _recent_failures(photo_id)
    while True:
        with connection.begin_nested() as pick:
            photo = connection.execute(text("""
                WITH ranked AS (
                    SELECT id, row_number() OVER (
                        PARTITION BY classroom_id, taken_on ORDER BY created_at, id
                    ) AS turn
                    FROM class_photos
                    WHERE org_id=(SELECT org_id FROM class_photos WHERE id=:id)
                )
                SELECT p.* FROM class_photos p JOIN ranked USING (id)
                WHERE p.status='processing' AND p.id <> ALL(CAST(:skipped AS uuid[]))
                ORDER BY ranked.turn, p.created_at, p.id
                LIMIT 1 FOR UPDATE OF p SKIP LOCKED
            """), {"id": photo_id, "skipped": skipped}).mappings().one_or_none()
            # QA 초기화가 검출 도중에도 사진을 지울 수 있게 행 잠금만 먼저 풀어요.
            pick.rollback()
        if photo is None:
            return None
        # 사진별 잠금은 저장까지 유지해요. 행 잠금을 푼 사이 다른 실행이 끝냈을 수도 있어요.
        if connection.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key,0))"),
                             {"key": f"photo:{photo['id']}"}):
            if connection.scalar(text("SELECT 1 FROM class_photos WHERE id=:id AND status='processing'"),
                                 {"id": photo["id"]}):
                yield photo
        skipped.append(str(photo["id"]))  # 실패 목록(문자열)과 섞이면 psycopg가 배열을 못 만들어요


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
        status = _photo_status(photo, data, detected, transaction)
        if status is None:
            return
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
            gallery = connection.execute(text("SELECT * FROM face_gallery WHERE org_id=:org ORDER BY id"),
                                         {"org": org}).mappings().all()
            score, faces = rules.analyze(photo, None, gallery, children, consented, detected=detected)
            if active:
                _validate_analysis(photo, children, consented, score, faces)
            for face in faces:
                connection.execute(text("""INSERT INTO class_photo_faces
                    (id,org_id,photo_id,box,det,embedding,decision,candidates,child_id)
                    VALUES (:id,:org_id,:photo_id,CAST(:box AS jsonb),:det,:embedding,:decision,CAST(:candidates AS jsonb),:child_id)
                """), {**face, "box": json.dumps(face["box"]), "candidates": json.dumps(face["candidates"])})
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


def pending():
    """주기 점검이 다시 보낼 사진. 방금 올린 사진은 첫 전달이 맡고(5분), 하루 넘게 실패한 사진은 더 보내지 않아요."""
    limit = 100
    query = text("""SELECT id,org_id,classroom_id,uploaded_by FROM class_photos WHERE status='processing'
            AND created_at < now() - interval '5 minutes' AND created_at > now() - CAST(:expire_after AS interval)
            ORDER BY created_at""").execution_options(yield_per=limit)
    checks, ids = {}, []
    with transaction() as connection, connection.execute(query, {"expire_after": EXPIRE_AFTER}) as rows:
        for photo in rows.mappings():
            # shortcut: 배정 일괄 조회가 생기면 사진별 시작 경로 확인을 대체한다.
            if _active(connection, photo["id"]):
                org = photo["org_id"]
                if org not in checks:
                    _, _, checks[org] = ports.consent(connection, org)
                if not checks[org](photo).ai_allowed:
                    continue
            ids.append(photo["id"])
            if len(ids) == limit:
                break
    return ids


def expire_failed():
    """하루 넘게 정리되지 않은 사진을 실패로 닫고 반별로 한 번씩 알려요."""
    query = text("""SELECT id,org_id,classroom_id,uploaded_by,taken_on FROM class_photos
        WHERE status='processing' AND created_at <= now()-CAST(:expire_after AS interval)
        ORDER BY created_at,id""")
    checks, candidates = {}, []
    with transaction() as connection:
        for photo in connection.execute(query, {"expire_after": EXPIRE_AFTER}).mappings():
            if _active(connection, photo["id"]):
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
                    recipients = rules.classroom_teacher_ids(classroom_id, teachers_of(org_id))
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
    # 전송 여부만 먼저 판단해요. 원 잠금 안에서는 그동안 바뀐 동의와 갤러리로 다시 판정해요.
    with transaction() as connection:
        if not connection.scalar(text("""SELECT 1 FROM class_photos
            WHERE id=:id AND org_id=:org AND sha256=:sha AND status='processing'"""),
                                 {"id": photo_id, "org": org, "sha": photo["sha256"]}):
            return None
        children, consented = context(connection, org)
        gallery = connection.execute(text("SELECT * FROM face_gallery WHERE org_id=:org ORDER BY id"),
                                     {"org": org}).mappings().all()
        ai_children = ai_consented_children(connection, org)
    _, preview = rules.analyze(photo, None, gallery, children, consented, detected=detected)
    # 업로드 직후라 교사가 확인한 얼굴이나 '아이 없음' 결정은 없어요.
    allowed = rules.photo_send_check(photo["classroom_id"], children, consented, ai_children,
                                     {row["child_id"] for row in gallery}, teachers=(), empty_by={})
    return photo_status(data, detected[0], allow_jev=allowed(photo_id, preview))


def day(user, classroom_id, taken_on):
    check_access(user, classroom_id)
    with transaction() as connection:
        rows = [dict(r) for r in connection.execute(text("""SELECT * FROM class_photos
            WHERE org_id=:org AND classroom_id=:class AND taken_on=:day AND status<>'removed' ORDER BY created_at,id"""),
            {"org": user.org_id, "class": classroom_id, "day": taken_on}).mappings()]
        return rules.day_view(rows, faces_of(connection, user.org_id, [p["id"] for p in rows]))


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
        return None
    try:
        return rules.face_embedding(media.path(photo["storage_path"]).read_bytes(), face["box"])
    except OSError:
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
            return {"photo_id": photo_id, "face_id": face_id, "child_id": child_id}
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
        event = record(connection, user, "class_photo_face_decided", photo_id=str(photo_id), face_id=str(face_id),
                       before=str(face["child_id"]) if face["child_id"] else None, child_id=str(child_id) if child_id else None)
        if active:
            review.finish(connection, photo, user.id, event["id"] + 1)
    forget(user.org_id)
    return {"photo_id": photo_id, "face_id": face_id, "child_id": child_id}


def confirm_no_children(user, photo_id, confirmed):
    with transaction() as connection:
        lock_org(connection, user.org_id)
        photo = checked(connection, user, photo_id, teacher=True)
        rules.check_no_children(photo, faces_of(connection, user.org_id, [photo_id]))
        record(connection, user, "class_photo_face_decided", photo_id=str(photo_id), no_children=confirmed)


def photo_send_check(connection, org_id, classroom_id, photo_ids):
    children, face_consented = context(connection, org_id)
    ai_children = ai_consented_children(connection, org_id)
    gallery = set(connection.scalars(text("SELECT DISTINCT child_id FROM face_gallery WHERE org_id=:org"),
                                     {"org": org_id}))
    # 먼저 최신 결정을 고른 뒤 취소 여부를 봐야 이전 확인이 되살아나지 않아요.
    rows = connection.execute(text("""
        SELECT DISTINCT ON (detail->>'photo_id') detail->>'photo_id', detail->'no_children', actor_id
        FROM events WHERE org_id=:org AND action='class_photo_face_decided' AND actor_type='user'
          AND actor_id IS NOT NULL AND detail ? 'no_children' AND detail->>'photo_id'=ANY(:ids)
        ORDER BY detail->>'photo_id', id DESC
    """), {"org": org_id, "ids": [str(key) for key in photo_ids]})
    empty_by = {key: actor for key, confirmed, actor in rows if confirmed is True}
    return rules.photo_send_check(classroom_id, children, face_consented, ai_children, gallery,
                                  teachers_of(org_id), empty_by)


def publish(user, classroom_id, taken_on, photo_ids):
    check_access(user, classroom_id)
    with transaction() as connection:
        lock_org(connection, user.org_id)
        faces = ports.face_metadata(connection, user.org_id, photo_ids)
        _, _, check = ports.consent(connection, user.org_id)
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
                                  face_consented, gallery, teachers_of(user.org_id))
        for photo in photos:
            if photo["status"] in ("processing", "failed") or check(photo, faces[photo["id"]], for_family=True).consent_missing:
                raise ApiError(409, "INVALID_TRANSITION")
        connection.execute(text("""UPDATE class_photos SET status='published',published_by=:user,published_at=now()
            WHERE org_id=:org AND id=ANY(:ids) AND status<>'published'"""),
            {"user": user.id, "org": user.org_id, "ids": photo_ids})
        record(connection, user, "class_photo_published", photo_ids=[str(p) for p in photo_ids])
    return {"photo_ids": photo_ids}


def parent_list(user):
    with transaction() as connection:
        rows = [dict(r) for r in connection.execute(text("""SELECT * FROM class_photos
            WHERE org_id=:org AND status='published' ORDER BY taken_on DESC,created_at DESC,id"""),
            {"org": user.org_id}).mappings()]
        faces = ports.face_metadata(connection, user.org_id, [p["id"] for p in rows])
        children, _, check = ports.consent(connection, user.org_id)
        return {"items": [rules.photo_view(p, parent=True) for p in rows
                          if rules.can_receive(user, p, faces[p["id"]], children)
                          and not check(p, faces[p["id"]], for_family=True).consent_missing]}


def file(user, photo_id):
    with transaction() as connection:
        photo = checked(connection, user, photo_id)
        rows = ports.face_metadata(connection, user.org_id, [photo_id])[photo_id]
        children, _, check = ports.consent(connection, user.org_id)
        # 발송한 알림장의 표지로도 철회된 사진을 다시 열 수 없게 먼저 검사한다.
        if user.role == "parent" and check(photo, rows, for_family=True).consent_missing:
            raise ApiError(404, "NOT_FOUND")
        if not config.settings.optional_features or (user.role == "parent" and not rules.can_receive(user, photo, rows, children)):
            input_id = connection.scalar(text("""
                SELECT i.id FROM daily_notes n JOIN daily_note_inputs i
                  ON (i.id,i.org_id,i.note_date)=(n.input_id,n.org_id,n.note_date)
                LEFT JOIN child_guardians g ON (g.child_id,g.org_id)=(n.child_id,n.org_id)
                WHERE n.org_id=:org AND n.status='sent' AND (:staff OR g.user_id=:user)
                  AND i.classroom_id=:class AND i.note_date=:day
                  AND i.activity_items @> CAST(:cover AS jsonb)"""),
                {"org": user.org_id, "user": user.id, "staff": user.role != "parent",
                 "class": photo["classroom_id"], "day": photo["taken_on"],
                 "cover": json.dumps([{"cover_photo_id": str(photo_id)}])})
            if not input_id or (user.role == "parent" and photo["status"] in ("processing", "failed")
                                and store.started_design(connection, "daily_note", input_id) == "a"):
                raise ApiError(404, "NOT_FOUND")
        return photo
