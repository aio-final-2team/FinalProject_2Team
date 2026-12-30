"""[제안] T54 SQLAlchemy Core 구현. 파일 바이트는 PG에 넣지 않아요."""

import json
import logging
from uuid import uuid4

from sqlalchemy import text

from app.core import class_photos as class_photo_rules, config, feed as rules, feed_ai, media
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.access_log import mark
from app.core.request_id import active_trace_id
from app.modules.notifications.notifications import enqueue

log = logging.getLogger(__name__)

NEIGHBORHOOD_SOURCE = """FROM feed_posts p JOIN organizations o ON o.id=p.org_id
    JOIN users u ON (u.id,u.org_id)=(p.author_id,p.org_id)
    WHERE p.org_id<>:org AND o.region=:region
      AND p.share_neighborhood AND p.lane='org' AND u.role='parent'
      AND p.status='published' AND p.deleted_at IS NULL"""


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
        SELECT c.*, coalesce(array_agg(g.user_id) FILTER (WHERE g.user_id IS NOT NULL), '{}') AS guardian_ids,
          EXISTS(SELECT 1 FROM child_guardians o JOIN user_consents s ON (s.user_id,s.org_id)=(o.user_id,o.org_id)
                 WHERE (o.child_id,o.org_id)=(c.id,c.org_id) AND s.item='neighborhood_share'
                   AND s.terms_version=:version) AS neighborhood_ok
        FROM children c LEFT JOIN child_guardians g ON (g.child_id,g.org_id)=(c.id,c.org_id)
        WHERE c.org_id=:org GROUP BY c.id
    """), {"org": user.org_id, "version": CONSENT_VERSION}).mappings()}
    classrooms = set(connection.scalars(text("SELECT id FROM classrooms WHERE org_id=:org"), {"org": user.org_id}))
    rules.lane_access(user, lane, target_id, classrooms, children, lambda status: deny(user, target_id, status))
    return children


def guardian_check(user, child_id):
    with transaction() as connection:
        child = connection.scalar(text("SELECT id FROM children WHERE id=:child AND org_id=:org"),
                                  {"child": child_id, "org": user.org_id})
        if child is None:
            deny(user, child_id, 404)
        linked = connection.scalar(text("SELECT EXISTS(SELECT 1 FROM child_guardians "
            "WHERE child_id=:child AND org_id=:org AND user_id=:user)"),
            {"child": child_id, "org": user.org_id, "user": user.id})
        if user.role != "parent" or not linked:
            deny(user, child_id)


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


def neighborhood_photos(connection, post_ids):
    """다른 원 학부모에게 보일 사진만 골라요. 표시된 아이마다 글쓴이의 자녀이거나 보호자가 동네 공개에 동의했어야 해요."""
    return [dict(p) for p in connection.execute(text("""
        SELECT f.* FROM feed_photos f JOIN feed_posts p ON (p.id,p.org_id)=(f.post_id,f.org_id)
        WHERE f.post_id=ANY(:ids) AND NOT EXISTS(
            SELECT 1 FROM feed_photo_children t WHERE (t.photo_id,t.org_id)=(f.id,f.org_id) AND NOT EXISTS(
                SELECT 1 FROM child_guardians g WHERE (g.child_id,g.org_id)=(t.child_id,t.org_id)
                  AND (g.user_id=p.author_id OR EXISTS(
                      SELECT 1 FROM user_consents s WHERE (s.user_id,s.org_id)=(g.user_id,g.org_id)
                        AND s.item='neighborhood_share' AND s.terms_version=:version))))
        ORDER BY f.created_at,f.id
    """), {"ids": post_ids, "version": CONSENT_VERSION}).mappings()]


def engagement(connection, user, post_id):
    return engagements(connection, user, [post_id])[post_id]


def engagements(connection, user, post_ids):
    """글마다 좋아요·댓글 수. 목록은 글 수만큼 묻지 않고 한 번에 읽어요."""
    return {row["id"]: {k: row[k] for k in ("like_count", "liked_by_me", "comment_count")}
            for row in connection.execute(text("""
        SELECT p.id,(SELECT count(*) FROM feed_likes WHERE post_id=p.id) AS like_count,
          EXISTS(SELECT 1 FROM feed_likes WHERE post_id=p.id AND user_id=:user) AS liked_by_me,
          (SELECT count(*) FROM feed_comments WHERE post_id=p.id AND deleted_at IS NULL) AS comment_count
        FROM unnest(CAST(:posts AS uuid[])) AS p(id)
    """), {"posts": [str(i) for i in post_ids], "user": user.id}).mappings()}


def view(connection, user, post, photos, children):
    return rules.post_view(user, post, photos, children) | engagement(connection, user, post["id"])


def interaction_post(connection, user, post_id, lock=False):
    own = connection.scalar(text("SELECT org_id FROM feed_posts WHERE id=:id"), {"id": post_id})
    if own == user.org_id:
        return checked(connection, user, post_id, lock=lock)[0]
    region = connection.scalar(text("SELECT region FROM organizations WHERE id=:org"), {"org": user.org_id})
    post = None
    if config.settings.optional_features and user.role == "parent" and region and region.strip():
        post = connection.execute(text("SELECT p.* " + NEIGHBORHOOD_SOURCE + """
            AND p.id=:post AND EXISTS(SELECT 1 FROM child_guardians WHERE org_id=:org AND user_id=:user)
        """ + (" FOR UPDATE OF p" if lock else "")),
            {"org": user.org_id, "region": region, "post": post_id, "user": user.id}).mappings().one_or_none()
    if post is None:
        deny(user, post_id, 404)
    return post


def like(user, post_id, value):
    with transaction() as connection:
        interaction_post(connection, user, post_id, lock=True)
        args = {"org": user.org_id, "post": post_id, "user": user.id}
        sql = ("INSERT INTO feed_likes(org_id,post_id,user_id) VALUES (:org,:post,:user) "
               "ON CONFLICT (post_id,user_id) DO NOTHING" if value else
               "DELETE FROM feed_likes WHERE post_id=:post AND user_id=:user")
        if connection.execute(text(sql), args).rowcount:
            record(connection, user, "feed_liked" if value else "feed_unliked", post_id=str(post_id))
        return engagement(connection, user, post_id)


COMMENT_ROWS = """
    SELECT c.*,(SELECT count(*) FROM feed_comment_likes l WHERE l.comment_id=c.id) AS like_count,
      EXISTS(SELECT 1 FROM feed_comment_likes l WHERE l.comment_id=c.id AND l.user_id=:user) AS liked_by_me,
      u.display_name AS author_name,u.role AS author_role,o.name AS author_org,
      t.author_id AS target_id,t.org_id AS target_org_id,tu.display_name AS target_name,tu.role AS target_role,
      tn.name AS target_org
    FROM feed_comments c JOIN feed_comments r ON r.id=coalesce(c.parent_id,c.id)
      JOIN users u ON u.id=c.author_id JOIN organizations o ON o.id=u.org_id
      LEFT JOIN feed_comments t ON t.id=c.reply_to_id AND c.parent_id IS NOT NULL
      LEFT JOIN users tu ON tu.id=t.author_id LEFT JOIN organizations tn ON tn.id=tu.org_id"""
# 지운 원댓글은 살아 있는 답글이 있을 때만 자리를 남겨요.
COMMENT_SHOWN = """c.post_id=:post AND (c.deleted_at IS NULL OR (c.parent_id IS NULL AND EXISTS(
    SELECT 1 FROM feed_comments a WHERE a.parent_id=c.id AND a.deleted_at IS NULL)))"""


def comment_view(user, post, row):
    target = row["target_id"] and {"author_id": row["target_id"], "org_id": row["target_org_id"],
                                   "name": row["target_name"], "org_name": row["target_org"], "role": row["target_role"]}
    return rules.comment_view(user, post, row, {"author_id": row["author_id"], "org_id": row["org_id"],
        "name": row["author_name"], "org_name": row["author_org"], "role": row["author_role"]}, target)


def comments(user, post_id, page, size):
    with transaction() as connection:
        post = interaction_post(connection, user, post_id)
        args = {"post": post_id, "user": user.id, "size": size, "offset": min((page-1)*size, 2**63-1)}
        total = connection.scalar(text("SELECT count(*) FROM feed_comments c WHERE " + COMMENT_SHOWN), args)
        # 원댓글은 오래된 순, 답글은 그 바로 밑이에요. 답글을 모르는 옛 앱도 이 순서로 한 줄씩 보여요.
        rows = connection.execute(text(COMMENT_ROWS + " WHERE " + COMMENT_SHOWN + """
            ORDER BY r.created_at,r.id,c.parent_id IS NOT NULL,c.created_at,c.id LIMIT :size OFFSET :offset"""), args)
        return {"items": [comment_view(user, post, r) for r in rows.mappings()],
                "total": total, "page": page, "size": size}


def comment(user, post_id, body, reply_to=None):
    with transaction() as connection:
        post = interaction_post(connection, user, post_id, lock=True)
        target = root = None
        if reply_to:
            target = _comment(connection, user, reply_to, post_id)
            root = target if target["parent_id"] is None else connection.execute(
                text("SELECT * FROM feed_comments WHERE id=:id"), {"id": target["parent_id"]}).mappings().one()
        row = connection.execute(text("""INSERT INTO feed_comments(org_id,post_id,author_id,body,parent_id,reply_to_id)
            VALUES (:org,:post,:author,:body,:parent,:target) RETURNING *"""),
            {"org": user.org_id, "post": post_id, "author": user.id, "body": body, "parent": root and root["id"],
             "target": target["id"] if target is not root else None}).mappings().one()
        record(connection, user, "feed_comment_created", post_id=str(post_id), comment_id=str(row["id"]))
        for uid, org, line, key in rules.comment_notices(user, post, row, [r for r in (root, target) if r]):
            enqueue(connection, {"id": row["id"], "org_id": org, "card_id": None, "created_at": row["created_at"]},
                    None, uid, "feed_comment", line, subject_id=post_id, subject_type="feed_post", dedupe_key=key)
        return comment_view(user, post, connection.execute(text(COMMENT_ROWS + " WHERE c.id=:id"),
                                                           {"id": row["id"], "user": user.id}).mappings().one())


def _comment(connection, user, comment_id, post_id=None):
    row = connection.execute(text("SELECT * FROM feed_comments WHERE id=:id AND deleted_at IS NULL"),
                             {"id": comment_id}).mappings().one_or_none()
    if row is None or post_id not in (None, row["post_id"]):
        deny(user, comment_id, 404)
    return row


def like_comment(user, comment_id, value):
    with transaction() as connection:
        post = interaction_post(connection, user, _comment(connection, user, comment_id)["post_id"], lock=True)
        _comment(connection, user, comment_id)  # 글을 잠그는 사이 지워졌을 수 있어요.
        args = {"org": user.org_id, "comment": comment_id, "user": user.id}
        sql = ("INSERT INTO feed_comment_likes(org_id,comment_id,user_id) VALUES (:org,:comment,:user) "
               "ON CONFLICT (comment_id,user_id) DO NOTHING" if value else
               "DELETE FROM feed_comment_likes WHERE comment_id=:comment AND user_id=:user")
        if connection.execute(text(sql), args).rowcount:
            record(connection, user, "feed_liked" if value else "feed_unliked",
                   post_id=str(post["id"]), comment_id=str(comment_id))
        count = connection.scalar(text("SELECT count(*) FROM feed_comment_likes WHERE comment_id=:comment"), args)
        return {"like_count": count, "liked_by_me": value}


def erase_comments(connection, where, **params):
    """고른 댓글의 내용과 좋아요를 지우고, 지운 시각만 남겨요. where는 코드에 적힌 조건만 받아요."""
    connection.execute(text(f"DELETE FROM feed_comment_likes WHERE comment_id IN (SELECT id FROM feed_comments WHERE {where})"),
                       params)
    return connection.execute(text("UPDATE feed_comments SET deleted_at=coalesce(deleted_at,CAST(:at AS timestamptz),now()),"
                                   f"body=:gone WHERE {where}"), {"at": None, **params, "gone": rules.ERASED}).rowcount


def delete_comment(user, comment_id):
    with transaction() as connection:
        row = _comment(connection, user, comment_id)
        post = interaction_post(connection, user, row["post_id"], lock=True)
        if not rules.can_delete_comment(user, post, row):
            deny(user, comment_id)
        if erase_comments(connection, "id=:id AND deleted_at IS NULL", id=comment_id):
            record(connection, user, "feed_comment_deleted", post_id=str(post["id"]), comment_id=str(comment_id))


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
        counts = engagements(connection, user, list(grouped))
        return {"items": [rules.post_view(user, p, grouped[p["id"]], children) | counts[p["id"]] for p in rows],
                "total": total, "page": page, "size": size}


def neighborhood(user, page, size, sort):
    with transaction() as connection:
        if user.role != "parent":
            deny(user, user.org_id)
        context(connection, user, "org", user.org_id)
        region = connection.scalar(text("SELECT region FROM organizations WHERE id=:org"), {"org": user.org_id})
        if not region or not region.strip():
            return rules.page([], page, size, sort)
        args = {"org": user.org_id, "region": region, "size": size, "offset": min((page-1)*size, 2**63-1)}
        total = connection.scalar(text("SELECT count(*) " + NEIGHBORHOOD_SOURCE), args)
        order = "DESC" if sort.startswith("-") else "ASC"
        rows = list(connection.execute(text("SELECT p.id,p.body,p.created_at,o.name " + NEIGHBORHOOD_SOURCE +
            f" ORDER BY p.created_at {order},p.id {order} LIMIT :size OFFSET :offset"), args).mappings())
        grouped = {p["id"]: [] for p in rows}
        for photo in neighborhood_photos(connection, list(grouped)):
            grouped[photo["post_id"]].append(photo)
        counts = engagements(connection, user, list(grouped))
        return {"items": [rules.neighborhood_view(p, p["name"], grouped[p["id"]]) | counts[p["id"]] for p in rows],
                "total": total, "page": page, "size": size}


def share_neighborhood(user, post_id, value):
    with transaction() as connection:
        post, children = checked(connection, user, post_id, lock=True)
        author_role = connection.scalar(text("SELECT role FROM users WHERE id=:id AND org_id=:org"),
                                        {"id": post["author_id"], "org": user.org_id})
        rules.check_sharing(user, post, author_role, lambda status: deny(user, post_id, status))
        if post["share_neighborhood"] != value:
            connection.execute(text("UPDATE feed_posts SET share_neighborhood=:value WHERE id=:id AND org_id=:org"),
                               {"value": value, "id": post_id, "org": user.org_id})
            record(connection, user, "neighborhood_shared" if value else "neighborhood_unshared", post_id=str(post_id))
            post["share_neighborhood"] = value
        return view(connection, user, post, photos(connection, user.org_id, [post_id]), children)


def create(user, lane, target_id, body, uploads, *, notify=False):
    from app.modules.photos import class_photos as engine
    saved = []
    try:
        with transaction() as connection:
            children = context(connection, user, lane, target_id)
            for _, _, tags in uploads:
                rules.tags_in_scope(lane, target_id, tags, children)
            grouped = feed_ai.groups(uploads)
            # 얼굴 찾기(가장 무거운 일)는 원 잠금 전에 끝내요. 그동안 같은 원의 사진 정리·아이 지정이 기다리지 않아요.
            detected = [class_photo_rules.detect(data) for data, _, _ in uploads]
            engine.lock_org(connection, user.org_id)
            _, consented = engine.context(connection, user.org_id)
            gallery = connection.execute(text("SELECT * FROM face_gallery WHERE org_id=:org "
                                              "AND source IS DISTINCT FROM 'enrollment' ORDER BY id"),
                                         {"org": user.org_id}).mappings().all()
            post = dict(connection.execute(text("""
                INSERT INTO feed_posts(org_id,lane,classroom_id,author_id,body)
                VALUES (:org,:lane,:class,:author,:body) RETURNING *
            """), {"org": user.org_id, "lane": lane, "class": target_id if lane == "class" else None,
                   "author": user.id, "body": body}).mappings().one())
            added = []
            for (data, metadata, tags), found in zip(uploads, detected):
                name = media.save(data, metadata)
                saved.append(name)
                photo_id = uuid4()
                connection.execute(text("""
                    INSERT INTO feed_photos(id,org_id,post_id,storage_path,media_type,size_bytes,sha256,created_at)
                    VALUES (:id,:org,:post,:path,:media_type,:size_bytes,:sha256,clock_timestamp())
                """), {**metadata, "id": photo_id, "org": user.org_id, "post": post["id"], "path": name})
                photo = feed_ai.analyze(user, post, {"id": photo_id, "org_id": user.org_id}, data, tags,
                                       gallery, children, consented, detected=found)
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
            event = record(connection, user, "feed_post_created", post_id=str(post["id"]), similar_pairs=grouped.pairs)
            if lane == "org" and notify:
                notify_org(connection, user, post, event)
            for group in grouped:
                for i in group:
                    connection.execute(text("UPDATE feed_photos SET similar_photo_ids=:ids WHERE id=:id"),
                        {"ids": [added[j]["id"] for j in group if j != i], "id": added[i]["id"]})
            for photo in added:
                for face in photo["faces"]:
                    notify_face(connection, event, photo["id"], face, children, consented)
            result = view(connection, user, post, photos(connection, user.org_id, [post["id"]]), children)
        return result
    except Exception:
        for name in saved:
            media.remove(name)
        raise


def detail(user, post_id):
    with transaction() as connection:
        post, children = checked(connection, user, post_id)
        return view(connection, user, post, photos(connection, user.org_id, [post_id]), children)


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
        row = connection.execute(text("""SELECT f.post_id,f.org_id,p.lane FROM feed_photos f
            JOIN feed_posts p ON (p.org_id,p.id)=(f.org_id,f.post_id) WHERE f.id=:id"""),
                                 {"id": photo_id}).mappings().one_or_none()
        if row is None:
            mark(resource="feed_photo")
            deny(user, photo_id, 404)
        lane = "neighborhood" if row["org_id"] != user.org_id else row["lane"]
        mark(resource=f"feed_photo.{lane}", result="denied")
        if row["org_id"] != user.org_id:
            region = connection.scalar(text("SELECT region FROM organizations WHERE id=:org"), {"org": user.org_id})
            if not config.settings.optional_features or user.role != "parent" or not region or not region.strip():
                deny(user, photo_id, 404)
            allowed = connection.scalar(text("SELECT p.id " + NEIGHBORHOOD_SOURCE + """
                AND p.id=:post AND EXISTS (SELECT 1 FROM child_guardians WHERE org_id=:org AND user_id=:user)
            """), {"org": user.org_id, "region": region, "post": row["post_id"], "user": user.id})
            if not allowed:
                deny(user, photo_id, 404)
            shared = next((p for p in neighborhood_photos(connection, [row["post_id"]]) if p["id"] == photo_id), None)
            if shared is None:  # 확인하는 사이 글이 지워져 사진 행이 없어졌어요.
                raise ApiError(404, "NOT_FOUND")
            return {**shared, "lane": "org"}
        post, children = checked(connection, user, row["post_id"])
        photo = next((p for p in photos(connection, user.org_id, [post["id"]]) if p["id"] == photo_id), None)
        if photo is None or not rules.visible(user, post, photo, children):  # 사이에 글이 지워졌으면 사진 행도 없어요.
            raise ApiError(404, "NOT_FOUND")
        return {**photo, "lane": post["lane"]}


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
    # 사진은 원 잠금 밖에서 다시 읽고, 잠근 뒤 권한·동의·현재 후보를 다시 확인해요.
    prepared = None
    if confirmed:
        photo = file(user, photo_id)
        with transaction() as connection:
            children, consented = engine.context(connection, user.org_id)
        prepared = feed_ai.confirm(user, photo, face_id, True, children, consented)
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
        face = feed_ai.confirm(user, photo, face_id, confirmed, children, consented, prepared)
        connection.execute(text("""UPDATE class_photo_faces SET child_id=:child_id,decision=:decision,embedding=:embedding,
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


def erase(connection, org_id, post_id, deleted_at=None):
    """지운 글은 글 내용·댓글·좋아요·사진 행을 지워요. 사진 행이 지워지면 거기서 찾은 얼굴 자료도 같이 지워져요(FK).
    누가 언제 지웠는지만 남고, 지울 사진 파일 이름을 돌려줘요."""
    cancel_notice(connection, org_id, post_id)
    key = {"id": post_id, "org": org_id, "gone": rules.ERASED, "at": deleted_at}
    connection.execute(text("""UPDATE feed_posts SET deleted_at=coalesce(deleted_at,CAST(:at AS timestamptz),now()),body=:gone
        WHERE id=:id AND org_id=:org"""), key)
    erase_comments(connection, "post_id=:id", id=post_id)
    connection.execute(text("DELETE FROM feed_likes WHERE post_id=:id AND org_id=:org"), key)
    connection.execute(text("""DELETE FROM feed_photo_children WHERE org_id=:org
        AND photo_id IN (SELECT id FROM feed_photos WHERE post_id=:id AND org_id=:org)"""), key)
    return list(connection.scalars(text(
        "DELETE FROM feed_photos WHERE post_id=:id AND org_id=:org RETURNING storage_path"), key))


def soft_delete(connection, user, post_id, **detail):
    record(connection, user, "feed_post_deleted", post_id=str(post_id), **detail)
    return erase(connection, user.org_id, post_id)


def delete(user, post_id):
    from agents.photos.org_model import forget
    from app.modules.photos.class_photos import lock_org
    with transaction() as connection:
        # 사진 행과 함께 얼굴 자료가 지워지니, 사진 정리·탈퇴와 같은 순서(원 잠금 → 글)로 잠가요.
        lock_org(connection, user.org_id)
        post, _ = checked(connection, user, post_id, lock=True, include_hidden=True, deleting=True)
        if post["author_id"] != user.id:
            deny(user, post_id)
        post_photos = photos(connection, user.org_id, [post_id])
        soft_delete(connection, user, post_id)
    if post_photos:
        forget(user.org_id)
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
            cancel_notice(connection, user.org_id, post_id)
            post["status"] = "hidden"
            record(connection, user, "feed_post_hidden", post_id=str(post_id))
        return view(connection, user, post, photos(connection, user.org_id, [post_id]), children)


def notify_org(connection, user, post, event):
    recipients = connection.scalars(text("""
        SELECT DISTINCT u.id FROM users u JOIN child_guardians g ON (g.user_id,g.org_id)=(u.id,u.org_id)
        JOIN children c ON (c.id,c.org_id)=(g.child_id,g.org_id)
        WHERE u.org_id=:org AND u.role='parent' AND u.is_active AND u.id<>:author AND c.withdrawn_at IS NULL
    """), {"org": user.org_id, "author": user.id})
    for recipient in recipients:
        enqueue(connection, event, None, recipient, "org_post", post["body"].strip().splitlines()[0],
                subject_id=post["id"], subject_type="feed_post", dedupe_key=f"org_post:{post['id']}:{recipient}")


def cancel_notice(connection, org_id, post_id):
    connection.execute(text("""
        DELETE FROM notifications WHERE org_id=:org AND kind='org_post' AND subject_id=:post
          AND (status='pending' OR (status='sent' AND pushed_at IS NULL))
    """), {"org": org_id, "post": post_id})
