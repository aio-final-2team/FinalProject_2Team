"""교사의 정리·확인·승인을 같은 트랜잭션에서 기록하고, 허용된 사진은 원본으로 줘요."""

import json
import logging
from datetime import UTC, datetime
from math import isfinite
from uuid import UUID

from sqlalchemy import text

from agents.photos.audit import reread as record_reread
from agents.photos.org_model import forget
from agents.photos.quality import BLUR_THRESHOLD
from app.core import access_log, class_photos as rules, config, media, scope, users
from app.core.db import transaction
from app.core.errors import ApiError
from app.modules.feed.feed import record
from app.modules.orchestration import store
from app.modules.photos import audit, ports, review
from app.modules.photos.ports import context as context, lock_org


def check_access(user, classroom_id, *, connection=None):
    if user.role not in ("teacher", "director"):
        raise ApiError(403, "FORBIDDEN_ROLE")
    scope.classroom_in_scope(user, classroom_id, connection=connection)


def checked(connection, user, photo_id, *, teacher=False):
    row = connection.execute(text("SELECT * FROM class_photos WHERE id=:id AND org_id=:org AND status<>'removed'"),
                             {"id": photo_id, "org": user.org_id}).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    if teacher or user.role != "parent":
        check_access(user, row["classroom_id"], connection=connection)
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


def create(user, classroom_id, taken_on, uploads):
    check_access(user, classroom_id)
    saved, photos = [], []
    try:
        with transaction() as connection:
            for data, metadata, _ in uploads:
                name = media.save(data, metadata, field="media.class_photo")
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


def _authorize(connection, photo, user=None):
    uploader = users.get_member(user.id if user else photo["uploaded_by"], connection=connection)
    if not uploader or not uploader.is_active or uploader.org_id != photo["org_id"]:
        raise PermissionError("업로더 권한이 만료됐어요")
    check_access(uploader, photo["classroom_id"], connection=connection)
    children, consented, check = ports.consent(connection, photo["org_id"])
    if _active(connection, photo["id"]) and not check(dict(photo, uploaded_by=uploader.id)).ai_allowed:
        raise ApiError(403, "CONSENT_REQUIRED")
    return children, consented


def run(photo_id):
    start = datetime.now(UTC)
    try:
        with transaction() as connection:
            photo = connection.execute(text("SELECT * FROM class_photos WHERE id=:id"),
                                       {"id": photo_id}).mappings().one_or_none()
            if photo is None or photo["status"] != "processing":
                return
            digest, original_org = photo["sha256"], photo["org_id"]
            active = _active(connection, photo_id)
            _authorize(connection, photo)
        # 얼굴 찾기(가장 무거운 일)는 원 잠금 밖에서 해요. 20장을 정리하는 동안에도 같은 원의 아이 지정·사진 보내기가 기다리지 않아요.
        detected = rules.detect(media.read(photo["storage_path"], field="media.class_photo"))
        with transaction() as connection:
            org = photo["org_id"]
            lock_org(connection, org)
            # 그새 지워졌거나(QA 초기화) 다른 실행이 먼저 끝냈으면 그대로 둬요
            photo = connection.execute(text("SELECT * FROM class_photos WHERE id=:id FOR UPDATE"),
                                       {"id": photo_id}).mappings().one_or_none()
            if photo is None or photo["status"] != "processing":
                return
            if photo["org_id"] != original_org or photo["sha256"] != digest:
                return
            children, consented = _authorize(connection, photo)
            gallery = connection.execute(text("SELECT * FROM face_gallery WHERE org_id=:org ORDER BY id"),
                                         {"org": org}).mappings().all()
            score, faces = rules.analyze(photo, None, gallery, children, consented, detected=detected)
            audit.analyzed(connection, photo, start, gallery, consented, score, faces)
            if active:
                _validate_analysis(photo, children, consented, score, faces)
            for face in faces:
                connection.execute(text("""INSERT INTO class_photo_faces
                    (id,org_id,photo_id,box,det,embedding,decision,candidates,child_id)
                    VALUES (:id,:org_id,:photo_id,CAST(:box AS jsonb),:det,:embedding,:decision,CAST(:candidates AS jsonb),:child_id)
                """), {**rules.stored_face(face), "box": json.dumps(face["box"]), "candidates": json.dumps(face["candidates"])})
            connection.execute(text("UPDATE class_photos SET blur_score=:score,status=:status WHERE id=:id"),
                               {"score": score, "status": "blurry" if score < BLUR_THRESHOLD else "ready", "id": photo_id})
            if active:
                review.finish(connection, photo, photo["uploaded_by"])
    except Exception as error:
        # processing을 유지해 주기 점검이 다시 전달할 수 있어요. 실패한 정리는 공개하지 않아요.
        logging.getLogger(__name__).error("사진 정리 실패 photo_id=%s error_type=%s", photo_id, type(error).__name__, exc_info=(type(error), None, None))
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
        children, consented = _authorize(connection, photo, user)
        rules.check_child(child_id, photo, children, consented)
        face = next((f for f in faces_of(connection, user.org_id, [photo_id]) if f["id"] == face_id), None)
    if face is None or face["embedding"] is not None or rules.erased(face):
        record_reread(skip="missing" if face is None else "erased" if rules.erased(face) else "existing")
        return None
    try:
        return rules.face_embedding(media.read(photo["storage_path"], field="media.class_photo"), face["box"])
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
            if child_id is not None and not check(dict(photo, uploaded_by=user.id)).ai_allowed:
                raise ApiError(403, "CONSENT_REQUIRED")
        else:
            children, consented = context(connection, user.org_id)
        rules.check_child(child_id, photo, children, consented)
        rows = faces_of(connection, user.org_id, [photo_id])
        face = next((f for f in rows if f["id"] == face_id), None)
        if face is None:
            raise ApiError(404, "NOT_FOUND")
        # 아이를 정하면 그 얼굴의 특징값을 남기고, 정한 것을 풀면 지워요.
        embedding = (rules.open_embedding(face["embedding"], table="class_photo_faces") or fresh) if child_id is not None else None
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
            {"child": child_id, "decision": "auto" if child_id else "unknown", "embedding": rules.seal_embedding(embedding, table="class_photo_faces"),
             "user": user.id, "id": face_id, "org": user.org_id})
        if child_id is not None:
            connection.execute(text("""INSERT INTO face_gallery(org_id,child_id,embedding,source,source_face_id)
                VALUES (:org,:child,:embedding,'confirmed',:face)"""),
                {"org": user.org_id, "child": child_id, "embedding": rules.seal_embedding(embedding, table="face_gallery"), "face": face_id})
        event = record(connection, user, "class_photo_face_decided", photo_id=str(photo_id), face_id=str(face_id),
                       **audit.decision(connection, photo, face, child_id),
                       before=str(face["child_id"]) if face["child_id"] else None, child_id=str(child_id) if child_id else None)
        if active:
            review.finish(connection, photo, user.id, event["id"] + 1)
    forget(user.org_id)
    return {"photo_id": photo_id, "face_id": face_id, "child_id": child_id}


def publish(user, classroom_id, taken_on, photo_ids):
    check_access(user, classroom_id)
    with transaction() as connection:
        lock_org(connection, user.org_id)
        faces = ports.face_metadata(connection, user.org_id, photo_ids)
        _, _, check = ports.consent(connection, user.org_id)
        for photo_id in photo_ids:
            photo = checked(connection, user, photo_id, teacher=True)
            if photo["classroom_id"] != classroom_id or photo["taken_on"] != taken_on:
                raise ApiError(404, "NOT_FOUND")
            if photo["status"] == "processing" or check(photo, faces[photo_id], for_family=True).consent_missing:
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
        access_log.mark(result="denied")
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
            if not input_id or (user.role == "parent" and photo["status"] == "processing"
                                and store.started_design(connection, "daily_note", input_id) == "a"):
                raise ApiError(404, "NOT_FOUND")
        return photo
