"""[제안] T54 메모리 구현. 요청 하나는 기존 저장소 잠금 안에서 처리해요."""

import logging
from uuid import uuid4

from app.core import config, feed as rules, feed_ai, media
from app.core.constants import CONSENT_VERSION
from app.core.errors import ApiError
from app.core.request_id import active_trace_id
from app.mock import store, notifications

log = logging.getLogger(__name__)


def record(user, action, **detail):
    state = store.state()
    state.events.append(store.Event(state.next_int(), user.org_id, action, actor_type="user", actor_id=user.id,
                                    detail={**detail, "trace_id": active_trace_id.get()}))
    return state.events[-1]


def deny(user, resource_id, status=403):
    record(user, "permission_denied", resource="feed", resource_id=str(resource_id))
    raise ApiError(status, "FORBIDDEN" if status == 403 else "NOT_FOUND")


def org_children(org_id):
    state = store.state()
    agreed = {uid for org, uid, item, version in state.consents
              if (org, item, version) == (org_id, "neighborhood_share", CONSENT_VERSION)}
    return {c.id: {**c.__dict__, "neighborhood_ok": bool(agreed.intersection(c.guardian_ids))}
            for c in state.children.values() if c.org_id == org_id}


def context(user, lane, target_id):
    state = store.state()
    children = org_children(user.org_id)
    classrooms = {c.id for c in state.classrooms.values() if c.org_id == user.org_id}
    rules.lane_access(user, lane, target_id, classrooms, children, lambda status: deny(user, target_id, status))
    return children


def guardian_check(user, child_id):
    with store._lock:
        child = store.state().children.get(child_id)
        if child is None or child.org_id != user.org_id:
            deny(user, child_id, 404)
        if user.role != "parent" or user.id not in child.guardian_ids:
            deny(user, child_id)


def checked(user, post_id, *, include_hidden=False, deleting=False):
    post = store.state().feed_posts.get(post_id)
    if post is None or post["org_id"] != user.org_id:
        deny(user, post_id, 404)
    children = {} if deleting and post["author_id"] == user.id else context(
        user, post["lane"], post["classroom_id"] or post["org_id"])
    if post["deleted_at"] or (post["status"] == "hidden" and not include_hidden):
        raise ApiError(404, "NOT_FOUND")
    return post, children


def photos(post_id):
    return [p for p in store.state().feed_photos.values() if p["post_id"] == post_id]


def neighborhood_photos(post):
    """다른 원 학부모에게 보일 사진만 골라요. 표시된 아이마다 글쓴이의 자녀이거나 보호자가 동네 공개에 동의했어야 해요."""
    children = org_children(post["org_id"])
    return [p for p in photos(post["id"]) if rules.shareable(post, p, children)]


def shared_with(user, post):
    state = store.state()
    region = state.organizations[user.org_id]["region"]
    return (config.settings.optional_features and user.role == "parent" and region and region.strip()
            and post["org_id"] != user.org_id
            and state.organizations[post["org_id"]]["region"] == region and post.get("share_neighborhood")
            and post["lane"] == "org" and state.users[post["author_id"]].role == "parent"
            and post["status"] == "published" and not post["deleted_at"])


def engagement(user, post_id):
    state = store.state()
    return {"like_count": sum(p == post_id for p, _ in state.feed_likes),
            "liked_by_me": (post_id, user.id) in state.feed_likes,
            "comment_count": sum(c["post_id"] == post_id and not c["deleted_at"] for c in state.feed_comments.values())}


def view(user, post, photos, children):
    return rules.post_view(user, post, photos, children) | engagement(user, post["id"])


def interaction_post(user, post_id):
    post = store.state().feed_posts.get(post_id)
    if post and post["org_id"] == user.org_id:
        return checked(user, post_id)[0]
    linked = any(c.org_id == user.org_id and user.id in c.guardian_ids for c in store.state().children.values())
    if not post or not linked or not shared_with(user, post):
        deny(user, post_id, 404)
    return post


def like(user, post_id, value):
    with store._lock:
        interaction_post(user, post_id)
        likes, key = store.state().feed_likes, (post_id, user.id)
        if value != (key in likes):
            if value:
                likes[key] = {"post_id": post_id, "user_id": user.id, "org_id": user.org_id, "created_at": store.now()}
            else:
                del likes[key]
            record(user, "feed_liked" if value else "feed_unliked", post_id=str(post_id))
        return engagement(user, post_id)


def comment_view(user, post, comment):
    state = store.state()

    def person(row):
        author = state.users[row["author_id"]]
        return {"author_id": author.id, "org_id": row["org_id"], "name": author.display_name,
                "org_name": state.organizations[row["org_id"]]["name"], "role": author.role}

    likes = {uid for cid, uid in state.feed_comment_likes if cid == comment["id"]}
    target = comment["parent_id"] and state.feed_comments.get(comment["reply_to_id"])
    return rules.comment_view(user, post, comment | {"like_count": len(likes), "liked_by_me": user.id in likes},
                              person(comment), person(target) if target else None)


def comments(user, post_id, page, size):
    with store._lock:
        post = interaction_post(user, post_id)
        rows = store.state().feed_comments
        answered = {c["parent_id"] for c in rows.values() if not c["deleted_at"]}
        shown = [c for c in rows.values() if c["post_id"] == post_id
                 and (not c["deleted_at"] or (c["parent_id"] is None and c["id"] in answered))]

        def order(c):
            root = rows[c["parent_id"] or c["id"]]
            return root["created_at"], root["id"], c["parent_id"] is not None, c["created_at"], c["id"]

        shown.sort(key=order)
        return {"items": [comment_view(user, post, c) for c in shown[(page-1)*size:page*size]],
                "total": len(shown), "page": page, "size": size}


def _comment(user, comment_id, post_id=None):
    row = store.state().feed_comments.get(comment_id)
    if not row or row["deleted_at"] or post_id not in (None, row["post_id"]):
        deny(user, comment_id, 404)
    return row


def comment(user, post_id, body, reply_to=None):
    with store._lock:
        post = interaction_post(user, post_id)
        rows = store.state().feed_comments
        target = _comment(user, reply_to, post_id) if reply_to else None
        root = rows[target["parent_id"]] if target and target["parent_id"] else target
        row = {"id": uuid4(), "org_id": user.org_id, "post_id": post_id, "author_id": user.id,
               "body": body, "created_at": store.now(), "deleted_at": None, "parent_id": root and root["id"],
               "reply_to_id": target["id"] if target is not root else None}
        rows[row["id"]] = row
        record(user, "feed_comment_created", post_id=str(post_id), comment_id=str(row["id"]))
        for uid, org, line, key in rules.comment_notices(user, post, row, [r for r in (root, target) if r]):
            event = store.Event(store.state().next_int(), org, "feed_comment_created", created_at=row["created_at"])
            notifications.create(event, uid, "feed_comment", line, subject_id=post_id,
                                 subject_type="feed_post", dedupe_key=key)
        return comment_view(user, post, row)


def like_comment(user, comment_id, value):
    with store._lock:
        post = interaction_post(user, _comment(user, comment_id)["post_id"])
        likes, key = store.state().feed_comment_likes, (comment_id, user.id)
        if value != (key in likes):
            if value:
                likes[key] = {"comment_id": comment_id, "user_id": user.id, "org_id": user.org_id, "created_at": store.now()}
            else:
                del likes[key]
            record(user, "feed_liked" if value else "feed_unliked", post_id=str(post["id"]), comment_id=str(comment_id))
        return {"like_count": sum(cid == comment_id for cid, _ in likes), "liked_by_me": value}


def erase_comment(row):
    likes = store.state().feed_comment_likes
    for key in [key for key in likes if key[0] == row["id"]]:
        del likes[key]
    row.update(deleted_at=row["deleted_at"] or store.now(), body=rules.ERASED)


def delete_comment(user, comment_id):
    with store._lock:
        row = _comment(user, comment_id)
        post = interaction_post(user, row["post_id"])
        if not rules.can_delete_comment(user, post, row):
            deny(user, comment_id)
        erase_comment(row)
        record(user, "feed_comment_deleted", post_id=str(post["id"]), comment_id=str(comment_id))


def check_access(user, lane, target_id):
    with store._lock:
        context(user, lane, target_id)


def listing(user, lane, target_id, page, size, sort):
    with store._lock:
        children = context(user, lane, target_id)
        items = [view(user, p, photos(p["id"]), children) for p in store.state().feed_posts.values()
                 if p["org_id"] == user.org_id and p["lane"] == lane and not p["deleted_at"]
                 and p["status"] == "published" and (lane == "org" or p["classroom_id"] == target_id)]
        return rules.page(items, page, size, sort)


def neighborhood(user, page, size, sort):
    with store._lock:
        if user.role != "parent":
            deny(user, user.org_id)
        context(user, "org", user.org_id)
        state = store.state()
        items = [rules.neighborhood_view(p, state.organizations[p["org_id"]]["name"], neighborhood_photos(p)) | engagement(user, p["id"])
                 for p in state.feed_posts.values() if shared_with(user, p)]
        return rules.page(items, page, size, sort)


def share_neighborhood(user, post_id, value):
    with store._lock:
        post, children = checked(user, post_id)
        rules.check_sharing(user, post, store.state().users[post["author_id"]].role,
                            lambda status: deny(user, post_id, status))
        if post.get("share_neighborhood", False) != value:
            record(user, "neighborhood_shared" if value else "neighborhood_unshared", post_id=str(post_id))
            post["share_neighborhood"] = value
        return view(user, post, photos(post_id), children)


def create(user, lane, target_id, body, uploads, *, notify=False):
    from app.mock import class_photos as engine
    with store._lock:
        children = context(user, lane, target_id)
        for _, _, tags in uploads:
            rules.tags_in_scope(lane, target_id, tags, children)
        grouped = feed_ai.groups(uploads)
        _, consented = engine.context(user.org_id)
        gallery = [g for g in store.state().face_gallery.values()
                   if g["org_id"] == user.org_id and g.get("source") != "enrollment"]
        post = {"id": uuid4(), "org_id": user.org_id, "lane": lane,
                "classroom_id": target_id if lane == "class" else None, "author_id": user.id, "body": body,
                "status": "published", "created_at": store.now(), "deleted_at": None}
        added = []
        try:
            for data, metadata, tags in uploads:
                added.append({"id": uuid4(), "post_id": post["id"], "org_id": user.org_id,
                              **metadata, "storage_path": media.save(data, metadata, mock=True), "child_ids": tags,
                              "created_at": store.now()})
                added[-1].update(feed_ai.analyze(user, post, added[-1], data, tags, gallery, children, consented))
        except Exception:
            for photo in added:
                media.remove(photo["storage_path"])
            raise
        store.state().feed_posts[post["id"]] = post
        store.state().feed_photos.update((p["id"], p) for p in added)
        for group in grouped:
            for i in group:
                added[i]["similar_photo_ids"] = [added[j]["id"] for j in group if j != i]
        event = record(user, "feed_post_created", post_id=str(post["id"]))
        if lane == "org" and notify:
            notify_org(user, post, event)
        for photo in added:
            for face in photo["faces"]:
                face.update(photo_id=None, feed_photo_id=photo["id"])
                store.state().class_photo_faces[face["id"]] = face
                notify_face(event, photo["id"], face, children, consented)
        return view(user, post, added, children)


def detail(user, post_id):
    with store._lock:
        post, children = checked(user, post_id)
        return view(user, post, photos(post_id), children)


def album(user, lane, target_id, child_id, page, size, sort):
    with store._lock:
        children = context(user, lane, target_id)
        if child_id is not None and (user.role != "parent" or child_id not in children
                                    or user.id not in children[child_id]["guardian_ids"]):
            deny(user, child_id)
        items = []
        for p in store.state().feed_posts.values():
            if (p["org_id"] != user.org_id or p["lane"] != lane or p["deleted_at"] or p["status"] != "published"
                    or (lane == "class" and p["classroom_id"] != target_id)):
                continue
            rows = photos(p["id"])
            selected = {p["id"] for p in rows if child_id is None or child_id in p["child_ids"]}
            items.extend(photo for photo in rules.post_view(user, p, rows, children)["photos"] if photo["id"] in selected)
        return rules.page(items, page, size, sort)


def file(user, photo_id):
    with store._lock:
        photo = store.state().feed_photos.get(photo_id)
        if photo is None:
            deny(user, photo_id, 404)
        if photo["org_id"] != user.org_id:
            post = store.state().feed_posts[photo["post_id"]]
            linked = any(c.org_id == user.org_id and user.id in c.guardian_ids
                         for c in store.state().children.values())
            if not linked or not shared_with(user, post) or photo not in neighborhood_photos(post):
                deny(user, photo_id, 404)
            return {**photo, "lane": "org"}
        post, children = checked(user, photo["post_id"])
        if not rules.visible(user, post, photo, children):
            raise ApiError(404, "NOT_FOUND")
        return {**photo, "lane": post["lane"]}


def notify_face(event, photo_id, face, children, consented):
    from app.mock.notifications import create
    if child := feed_ai.candidate(face, children, consented):
        for guardian in children[child]["guardian_ids"]:
            create(event, guardian, "photo_face_candidate", subject_id=photo_id, subject_type="feed_photo",
                   dedupe_key=f"feed-face:{face['id']}:{child}:{guardian}")


def review(user, photo_id):
    from app.mock.class_photos import context
    with store._lock:
        photo = file(user, photo_id)
        children, consented = context(user.org_id)
        return feed_ai.review(user, photo, children, consented)


def confirm(user, photo_id, face_id, confirmed):
    from app.mock.class_photos import context
    from agents.photos.org_model import forget
    with store._lock:
        file(user, photo_id)
        photo = store.state().feed_photos[photo_id]
        children, consented = context(user.org_id)
        face = feed_ai.confirm(user, photo, face_id, confirmed, children, consented)
        face["decided_at"] = store.now()
        photo["faces"] = [face if f["id"] == face_id else f for f in photo["faces"]]
        store.state().class_photo_faces[face_id] = face
        if confirmed:
            photo["child_ids"] = [*photo["child_ids"], face["child_id"]]
            key = uuid4()
            store.state().face_gallery[key] = {"id": key, "org_id": user.org_id, "child_id": face["child_id"],
                "embedding": face["embedding"], "source": "confirmed", "source_face_id": face_id}
        event = record(user, "feed_face_decided", photo_id=str(photo_id), face_id=str(face_id), confirmed=confirmed)
        notify_face(event, photo_id, face, children, consented)
        forget(user.org_id)
        return review(user, photo_id)


def erase(post_id):
    """DB 저장소의 erase와 같아요. 글 내용·댓글·좋아요·사진 행과 거기서 찾은 얼굴 자료를 지우고 파일 이름을 돌려줘요."""
    state = store.state()
    post = state.feed_posts[post_id]
    cancel_notice(post_id)
    post.update(deleted_at=post["deleted_at"] or store.now(), body=rules.ERASED)
    for comment in state.feed_comments.values():
        if comment["post_id"] == post_id:
            erase_comment(comment)
    for key in [key for key in state.feed_likes if key[0] == post_id]:
        del state.feed_likes[key]
    gone = [state.feed_photos.pop(photo["id"]) for photo in photos(post_id)]
    faces = {face["id"] for photo in gone for face in photo.get("faces", [])}
    for face_id in faces:
        state.class_photo_faces.pop(face_id, None)
    state.face_gallery = {key: g for key, g in state.face_gallery.items() if g["source_face_id"] not in faces}
    return [photo["storage_path"] for photo in gone]


def soft_delete(user, post_id, **detail):
    record(user, "feed_post_deleted", post_id=str(post_id), **detail)
    return erase(post_id)


def delete(user, post_id):
    from agents.photos.org_model import forget
    with store._lock:
        post, _ = checked(user, post_id, include_hidden=True, deleting=True)
        if post["author_id"] != user.id:
            deny(user, post_id)
        post_photos = photos(post_id)
        soft_delete(user, post_id)
        if post_photos:
            forget(user.org_id)
    for photo in post_photos:
        try:
            media.remove(photo["storage_path"])
        except OSError:
            log.warning("feed_photo_delete_failed photo_id=%s", photo["id"])


def hide(user, post_id):
    with store._lock:
        post, children = checked(user, post_id, include_hidden=True)
        if post["lane"] != "org" or user.role != "director":
            deny(user, post_id)
        if post["status"] != "hidden":
            cancel_notice(post_id)
            post["status"] = "hidden"
            record(user, "feed_post_hidden", post_id=str(post_id))
        return view(user, post, photos(post_id), children)


def notify_org(user, post, event):
    state = store.state()
    recipients = {uid for child in state.children.values() if child.org_id == user.org_id
                  for uid in child.guardian_ids if uid != user.id}
    for uid in recipients:
        recipient = state.users.get(uid)
        if recipient and recipient.org_id == user.org_id and recipient.role == "parent" and recipient.is_active:
            notifications.create(event, uid, "org_post", post["body"].strip().splitlines()[0], post["id"],
                                 subject_type="feed_post", dedupe_key=f"org_post:{post['id']}:{uid}")


def cancel_notice(post_id):
    state = store.state()
    state.notifications = {key: n for key, n in state.notifications.items()
                           if not (n.kind == "org_post" and n.subject_id == post_id and n.status == "pending")}
