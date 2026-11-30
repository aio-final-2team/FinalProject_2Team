"""[제안] T54 SQLAlchemy Core 구현. 파일 바이트는 PG에 넣지 않아요."""

import json
import logging
from uuid import uuid4

from sqlalchemy import text

from app.core import feed as rules, feed_ai, class_photos, media
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.request_id import active_trace_id

log = logging.getLogger(__name__)


def record(connection, user, action, **detail):
    event = connection.execute(text("""
        INSERT INTO events(org_id,actor_type,actor_id,action,detail)
        VALUES (:org,'user',:actor,:action,CAST(:detail AS jsonb)) RETURNING *
    """), {"org": user.org_id, "actor": user.id, "action": action,
           "detail": json.dumps({**detail, "trace_id": active_trace_id.get()})}).mappings().one()
    return event


def deny(user, resource_id, status=403):
    # 오류로 업무 트랜잭션이 롤백되어도 권한 거부는 남겨요.
    with transaction() as connection:
        record(connection, user, "permission_denied", resource="feed", resource_id=str(resource_id))
    raise ApiError(status, "FORBIDDEN" if status == 403 else "NOT_FOUND")


def context(connection, user, lane, target_id):
    children = {r["id"]: dict(r) for r in connection.execute(text("""
        SELECT c.*, coalesce(array_agg(g.user_id) FILTER (WHERE g.user_id IS NOT NULL), '{}') AS guardian_ids
        FROM children c LEFT JOIN child_guardians g ON (g.child_id,g.org_id)=(c.id,c.org_id)
        WHERE c.org_id=:org GROUP BY c.id
    """), {"org": user.org_id}).mappings()}
    classrooms = set(connection.scalars(text("SELECT id FROM classrooms WHERE org_id=:org"), {"org": user.org_id}))
    rules.lane_access(user, lane, target_id, classrooms, children, lambda status: deny(user, target_id, status))
    return children


def checked(connection, user, post_id, *, lock=False, include_hidden=False, deleting=False):
    row = connection.execute(text("SELECT * FROM feed_posts WHERE id=:id AND org_id=:org" +
                                  (" FOR UPDATE" if lock else "")), {"id": post_id, "org": user.org_id}).mappings().one_or_none()
    if row is None:
        deny(user, post_id, 404)
    post = dict(row)
    children = {} if deleting and post["author_id"] == user.id else context(
        connection, user, post["lane"], post["classroom_id"] or post["org_id"])
    if post["deleted_at"] or (post["status"] == "hidden" and not include_hidden):
        raise ApiError(404, "NOT_FOUND")
    return post, children


def photos(connection, org_id, post_ids):
    items = [dict(p) for p in connection.execute(text("""
        SELECT p.*, ARRAY(SELECT t.child_id FROM feed_photo_children t
                         WHERE t.photo_id=p.id AND t.org_id=p.org_id ORDER BY t.child_id) AS child_ids
        FROM feed_photos p WHERE p.org_id=:org AND p.post_id = ANY(:ids) ORDER BY p.created_at,p.id
    """), {"org": org_id, "ids": post_ids}).mappings()]
    faces = [dict(f) for f in connection.execute(text("SELECT * FROM class_photo_faces WHERE org_id=:org "
             "AND feed_photo_id=ANY(:ids) ORDER BY id"), {"org": org_id, "ids": [p["id"] for p in items]}).mappings()]
    for photo in items:
        photo["faces"] = [f for f in faces if f["feed_photo_id"] == photo["id"]]
    return items


def posts(connection, user, lane, target_id, *, page=None, size=None, sort="-created_at"):
    order = "DESC" if sort.startswith("-") else "ASC"
    # PostgreSQL OFFSET은 bigint예요. 그보다 큰 페이지도 기존처럼 빈 목록으로 답해요.
    offset = min((page - 1) * size, 2**63 - 1) if page is not None else 0
    return [dict(p) for p in connection.execute(text("""
        SELECT * FROM feed_posts WHERE org_id=:org AND lane=:lane AND status='published' AND deleted_at IS NULL
          AND (:lane='org' OR classroom_id=:target)
    """ + f" ORDER BY created_at {order}, id {order}" + (" LIMIT :size OFFSET :offset" if page is not None else "")),
        {"org": user.org_id, "lane": lane, "target": target_id, "size": size, "offset": offset}).mappings()]


def check_access(user, lane, target_id):
    with transaction() as connection:
        context(connection, user, lane, target_id)


def listing(user, lane, target_id, page, size, sort):
    with transaction() as connection:
        children = context(connection, user, lane, target_id)
        total = connection.scalar(text("""
            SELECT count(*) FROM feed_posts WHERE org_id=:org AND lane=:lane AND status='published'
              AND deleted_at IS NULL AND (:lane='org' OR classroom_id=:target)
        """), {"org": user.org_id, "lane": lane, "target": target_id})
        rows = posts(connection, user, lane, target_id, page=page, size=size, sort=sort)
        grouped = {p["id"]: [] for p in rows}
        for photo in photos(connection, user.org_id, list(grouped)):
            grouped[photo["post_id"]].append(photo)
        return {"items": [rules.post_view(user, p, grouped[p["id"]], children) for p in rows],
                "total": total, "page": page, "size": size}


def create(user, lane, target_id, body, uploads):
    from app.modules.photos import class_photos as engine
    saved = []
    try:
        with transaction() as connection:
            children = context(connection, user, lane, target_id)
            for _, _, tags in uploads:
                rules.tags_in_scope(lane, target_id, tags, children)
            grouped = feed_ai.groups(uploads)
            engine.lock_org(connection, user.org_id)
            _, consented = engine.context(connection, user.org_id)
            gallery = connection.execute(text("SELECT * FROM face_gallery WHERE org_id=:org ORDER BY id"),
                                         {"org": user.org_id}).mappings().all()
            post = dict(connection.execute(text("""
                INSERT INTO feed_posts(org_id,lane,classroom_id,author_id,body)
                VALUES (:org,:lane,:class,:author,:body) RETURNING *
            """), {"org": user.org_id, "lane": lane, "class": target_id if lane == "class" else None,
                   "author": user.id, "body": body}).mappings().one())
            added = []
            for data, metadata, tags in uploads:
                name = media.save(data, metadata)
                saved.append(name)
                photo_id = uuid4()
                connection.execute(text("""
                    INSERT INTO feed_photos(id,org_id,post_id,storage_path,media_type,size_bytes,sha256,created_at)
                    VALUES (:id,:org,:post,:path,:media_type,:size_bytes,:sha256,clock_timestamp())
                """), {**metadata, "id": photo_id, "org": user.org_id, "post": post["id"], "path": name})
                photo = feed_ai.analyze(user, post, {"id": photo_id, "org_id": user.org_id}, data, tags,
                                       gallery, children, consented)
                added.append(photo)
                connection.execute(text("UPDATE feed_photos SET blur_score=:score WHERE id=:id"),
                                   {"score": photo["blur_score"], "id": photo_id})
                for face in photo["faces"]:
                    connection.execute(text("""INSERT INTO class_photo_faces
                        (id,org_id,feed_photo_id,box,det,embedding,decision,candidates,child_id)
                        VALUES (:id,:org_id,:photo_id,CAST(:box AS jsonb),:det,:embedding,:decision,CAST(:candidates AS jsonb),:child_id)
                    """), {**face, "box": json.dumps(face["box"]), "candidates": json.dumps(face["candidates"])})
                tags = photo["child_ids"]
                for child_id in tags:
                    connection.execute(text("""
                        INSERT INTO feed_photo_children(photo_id,org_id,child_id) VALUES (:photo,:org,:child)
                    """), {"photo": photo_id, "org": user.org_id, "child": child_id})
            event = record(connection, user, "feed_post_created", post_id=str(post["id"]))
            for group in grouped:
                for i in group:
                    connection.execute(text("UPDATE feed_photos SET similar_photo_ids=:ids WHERE id=:id"),
                        {"ids": [added[j]["id"] for j in group if j != i], "id": added[i]["id"]})
            for photo in added:
                for face in photo["faces"]:
                    notify_face(connection, event, photo["id"], face, children, consented)
            result = rules.post_view(user, post, photos(connection, user.org_id, [post["id"]]), children)
        return result
    except Exception:
        for name in saved:
            media.remove(name)
        raise


def detail(user, post_id):
    with transaction() as connection:
        post, children = checked(connection, user, post_id)
        return rules.post_view(user, post, photos(connection, user.org_id, [post_id]), children)


def album(user, lane, target_id, child_id, page, size, sort):
    with transaction() as connection:
        children = context(connection, user, lane, target_id)
        if child_id is not None and (user.role != "parent" or child_id not in children
                                    or user.id not in children[child_id]["guardian_ids"]):
            deny(user, child_id)
        items = []
        for post in posts(connection, user, lane, target_id):
            rows = photos(connection, user.org_id, [post["id"]])
            selected = {p["id"] for p in rows if child_id is None or child_id in p["child_ids"]}
            items.extend(p for p in rules.post_view(user, post, rows, children)["photos"] if p["id"] in selected)
        return rules.page(items, page, size, sort)


def file(user, photo_id):
    with transaction() as connection:
        row = connection.execute(text("SELECT post_id FROM feed_photos WHERE id=:id AND org_id=:org"),
                                 {"id": photo_id, "org": user.org_id}).mappings().one_or_none()
        if row is None:
            deny(user, photo_id, 404)
        post, children = checked(connection, user, row["post_id"])
        photo = next(p for p in photos(connection, user.org_id, [post["id"]]) if p["id"] == photo_id)
        if not rules.visible(user, post, photo, children):
            raise ApiError(404, "NOT_FOUND")
        photo["mask_boxes"] = class_photos.mask_boxes(user, photo, photo["faces"], children)
        return photo


def notify_face(connection, event, photo_id, face, children, consented):
    from app.modules.notifications.notifications import enqueue
    if child := feed_ai.candidate(face, children, consented):
        for guardian in children[child]["guardian_ids"]:
            enqueue(connection, event, None, guardian, "photo_face_candidate", subject_id=photo_id,
                    subject_type="feed_photo", dedupe_key=f"feed-face:{face['id']}:{child}:{guardian}")


def review(user, photo_id):
    photo = file(user, photo_id)
    from app.modules.photos.class_photos import context
    with transaction() as connection:
        children, consented = context(connection, user.org_id)
        return feed_ai.review(user, photo, children, consented)


def confirm(user, photo_id, face_id, confirmed):
    from app.modules.photos import class_photos as engine
    from agents.photos.org_model import forget
    with transaction() as connection:
        engine.lock_org(connection, user.org_id)
        row = connection.execute(text("SELECT post_id FROM feed_photos WHERE id=:id AND org_id=:org"),
                                 {"id": photo_id, "org": user.org_id}).mappings().one_or_none()
        if row is None:
            deny(user, photo_id, 404)
        post, children = checked(connection, user, row["post_id"])
        photo = next(p for p in photos(connection, user.org_id, [row["post_id"]]) if p["id"] == photo_id)
        if not rules.visible(user, post, photo, children):
            raise ApiError(404, "NOT_FOUND")
        children, consented = engine.context(connection, user.org_id)
        face = feed_ai.confirm(user, photo, face_id, confirmed, children, consented)
        connection.execute(text("""UPDATE class_photo_faces SET child_id=:child_id,decision=:decision,
            candidates=CAST(:candidates AS jsonb),decided_by=:user,decided_at=now() WHERE id=:id AND org_id=:org"""),
            {**face, "candidates": json.dumps(face["candidates"]), "user": user.id, "org": user.org_id})
        if confirmed:
            connection.execute(text("INSERT INTO feed_photo_children(photo_id,org_id,child_id) VALUES (:photo,:org,:child)"),
                               {"photo": photo_id, "org": user.org_id, "child": face["child_id"]})
            connection.execute(text("""INSERT INTO face_gallery(org_id,child_id,embedding,source,source_face_id)
                VALUES (:org,:child,:embedding,'confirmed',:face)"""),
                {"org": user.org_id, "child": face["child_id"], "embedding": face["embedding"], "face": face_id})
        event = record(connection, user, "feed_face_decided", photo_id=str(photo_id), face_id=str(face_id), confirmed=confirmed)
        notify_face(connection, event, photo_id, face, children, consented)
    forget(user.org_id)
    return review(user, photo_id)


def delete(user, post_id):
    with transaction() as connection:
        post, _ = checked(connection, user, post_id, lock=True, include_hidden=True, deleting=True)
        if post["author_id"] != user.id:
            deny(user, post_id)
        post_photos = photos(connection, user.org_id, [post_id])
        connection.execute(text("UPDATE feed_posts SET deleted_at=now() WHERE id=:id AND org_id=:org"),
                           {"id": post_id, "org": user.org_id})
        record(connection, user, "feed_post_deleted", post_id=str(post_id))
    # DB 커밋 실패 때는 파일을 보존해요. 디스크 정리 실패는 고아 파일만 남겨요.
    for photo in post_photos:
        try:
            media.remove(photo["storage_path"])
        except OSError:
            log.warning("feed_photo_delete_failed photo_id=%s", photo["id"])


def hide(user, post_id):
    with transaction() as connection:
        post, children = checked(connection, user, post_id, lock=True, include_hidden=True)
        if post["lane"] != "org" or user.role != "director":
            deny(user, post_id)
        if post["status"] != "hidden":
            connection.execute(text("UPDATE feed_posts SET status='hidden' WHERE id=:id AND org_id=:org"),
                               {"id": post_id, "org": user.org_id})
            post["status"] = "hidden"
            record(connection, user, "feed_post_hidden", post_id=str(post_id))
        return rules.post_view(user, post, photos(connection, user.org_id, [post_id]), children)


def photo_scope(user, child_id, value=None):
    with transaction() as connection:
        child = connection.execute(text("SELECT * FROM children WHERE id=:id AND org_id=:org" +
                                        (" FOR NO KEY UPDATE" if value is not None else "")),
                                   {"id": child_id, "org": user.org_id}).mappings().one_or_none()
        if child is None:
            deny(user, child_id, 404)
        guardian = connection.scalar(text("""
            SELECT EXISTS(SELECT 1 FROM child_guardians WHERE child_id=:child AND org_id=:org AND user_id=:user)
        """), {"child": child_id, "org": user.org_id, "user": user.id})
        if user.role != "parent" or not guardian:
            deny(user, child_id)
        scope = child["photo_scope"]
        if value is not None and value != scope:
            connection.execute(text("UPDATE children SET photo_scope=:scope WHERE id=:id AND org_id=:org"),
                               {"scope": value, "id": child_id, "org": user.org_id})
            record(connection, user, "photo_scope_changed", child_id=str(child_id), before=scope, after=value)
            scope = value
        return {"child_id": child_id, "photo_scope": scope}
