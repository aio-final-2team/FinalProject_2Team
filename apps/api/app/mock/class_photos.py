"""DB 판과 같은 정리 규칙을 쓰고, 확인한 얼굴도 원별 메모리에 남겨요."""

from uuid import UUID, uuid4
import logging

from agents.photos.org_model import forget
from agents.photos.quality import BLUR_THRESHOLD
from app.core import class_photos as rules, config, media, note_activities
from app.core.constants import CONSENT_VERSION
from app.core.errors import ApiError
from app.mock import store
from app.mock.feed import record


def check_access(user, classroom_id):
    if user.role not in ("teacher", "director"):
        raise ApiError(403, "FORBIDDEN_ROLE")
    store.classroom_in_scope(user, classroom_id)


def context(org_id):
    children = {c.id: c.__dict__ for c in store.state().children.values() if c.org_id == org_id}
    agreed = {uid for org, uid, item, version in store.state().consents
              if (org, item, version) == (org_id, "child_face", CONSENT_VERSION)}
    return children, {c for c, row in children.items() if agreed.intersection(row["guardian_ids"])}


def checked(user, photo_id, *, teacher=False):
    photo = store.state().class_photos.get(photo_id)
    if photo is None or photo["org_id"] != user.org_id or photo["status"] == "removed":
        raise ApiError(404, "NOT_FOUND")
    if teacher or user.role != "parent":
        check_access(user, photo["classroom_id"])
    return photo


def faces_of(photo_id):
    return sorted((f for f in store.state().class_photo_faces.values() if f["photo_id"] == photo_id), key=lambda f: f["id"])


def cover_photos(org_id):
    """알림장 표지로 쓸 사진에, 보여 주지 않을 아이를 함께 붙여요."""
    children, consented = context(org_id)
    def hidden(p):
        return rules.hidden_children(faces_of(p["id"]), children, consented)
    return [{**p, "hidden": hidden(p), "audience": rules.audience(p, faces_of(p["id"]), children, hidden(p))}
            for p in store.state().class_photos.values() if p["org_id"] == org_id]


def create(user, classroom_id, taken_on, uploads):
    with store._lock:
        check_access(user, classroom_id)
        photos = []
        try:
            for data, metadata, _ in uploads:
                photos.append({"id": uuid4(), "org_id": user.org_id, "classroom_id": classroom_id,
                               "uploaded_by": user.id, "taken_on": taken_on, "status": "processing", **metadata,
                               "storage_path": media.save(data, metadata, mock=True), "blur_score": None,
                               "published_by": None, "published_at": None, "sent_audience": None,
                               "created_at": store.now()})
        except Exception:
            for photo in photos:
                media.remove(photo["storage_path"])
            raise
        store.state().class_photos.update((p["id"], p) for p in photos)
        record(user, "class_photo_uploaded", photo_ids=[str(p["id"]) for p in photos])
        return [rules.photo_view(p) for p in photos]


def run(photo_id):
    with store._lock:
        state = store.state()
        photo = state.class_photos.get(photo_id)
        if photo is None or photo["status"] != "processing":
            return
        children, consented = context(photo["org_id"])
        gallery = [g for g in state.face_gallery.values() if g["org_id"] == photo["org_id"]]
        try:
            score, faces = rules.analyze(photo, media.path(photo["storage_path"]).read_bytes(), gallery, children, consented)
        except Exception as error:
            logging.getLogger(__name__).error("사진 정리 실패 photo_id=%s error_type=%s", photo_id, type(error).__name__)
            return
        state.class_photo_faces.update((f["id"], f) for f in faces)
        photo.update(blur_score=score, status="blurry" if score < BLUR_THRESHOLD else "ready")


def sent_note_cover_ids(org_id, classroom_id, taken_on):
    state = store.state()
    covers = set()
    for note in state.notes.values():
        if note.org_id != org_id or note.status != "sent" or note.note_date != taken_on:
            continue
        entry = state.note_inputs.get(note.input_id)
        if entry is None or entry.classroom_id != classroom_id:
            continue
        for item in entry.activity_items:
            if item.get("cover_photo_id"):
                covers.add(str(item["cover_photo_id"]))
    return covers


def initial_sent_audience(org_id, photo_id):
    pid = str(photo_id)
    for ev in store.state().events:
        if ev.org_id == org_id and ev.action == "class_photo_published":
            audiences = ev.detail.get("sent_audiences")
            if isinstance(audiences, dict) and pid in audiences:
                raw = audiences[pid]
                return [UUID(str(cid)) for cid in raw] if isinstance(raw, list) else None
    return None


def remaining_copies(photo, user_id):
    state = store.state()
    matches = []
    for fp in state.feed_photos.values():
        if fp["org_id"] != photo["org_id"] or fp.get("sha256") != photo.get("sha256"):
            continue
        post = state.feed_posts.get(fp["post_id"])
        if post is None:
            continue
        matches.append((post, fp["id"]))
    matches.sort(key=lambda pair: (pair[0]["created_at"], str(pair[0]["id"])), reverse=True)
    org_posts, seen_org, class_posts, feed_photo_ids = [], set(), set(), set()
    for post, fp_id in matches:
        feed_photo_ids.add(fp_id)
        if post["deleted_at"] is not None or post["status"] != "published":
            continue
        if post["lane"] == "org":
            if post["id"] not in seen_org:
                seen_org.add(post["id"])
                org_posts.append({
                    "post_id": post["id"],
                    "lane": "org",
                    "created_at": post["created_at"],
                    "can_delete": post["author_id"] == user_id,
                })
        elif post["lane"] == "class":
            class_posts.add(post["id"])
    gv_count = sum(
        1 for gv in state.growth_videos.values()
        if gv["org_id"] == photo["org_id"] and gv["status"] in ("queued", "running", "done")
        and feed_photo_ids.intersection(gv["photo_ids"])
    ) if feed_photo_ids else 0
    return {
        "org_posts": org_posts,
        "class_post_count": len(class_posts),
        "growth_video_count": gv_count,
    }


def day(user, classroom_id, taken_on):
    with store._lock:
        check_access(user, classroom_id)
        rows = [p for p in store.state().class_photos.values() if p["org_id"] == user.org_id
                and p["classroom_id"] == classroom_id and p["taken_on"] == taken_on and p["status"] != "removed"]
        return rules.day_view(
            rows,
            [f for p in rows for f in faces_of(p["id"])],
            empty_by(user.org_id),
            sent_note_ids=sent_note_cover_ids(user.org_id, classroom_id, taken_on),
        )


def assign(user, photo_id, face_id, child_id):
    with store._lock:
        photo = checked(user, photo_id, teacher=True)
        children, consented = context(user.org_id)
        rules.check_child(child_id, photo, children, consented)
        rows = faces_of(photo_id)
        face = next((f for f in rows if f["id"] == face_id), None)
        if face is None:
            raise ApiError(404, "NOT_FOUND")
        if rules.erased(face):
            raise ApiError(409, "INVALID_TRANSITION", problem="얼굴 자료가 지워졌어요. 사진을 다시 올려 주세요.")
        # 아이를 정하면 그 얼굴의 특징값을 남기고(없으면 사진에서 다시 읽어요), 정한 것을 풀면 지워요.
        embedding = None
        if child_id is not None:
            embedding = face["embedding"]
            if embedding is None:
                try:
                    embedding = rules.face_embedding(media.path(photo["storage_path"]).read_bytes(), face["box"])
                except OSError:
                    embedding = None
            if embedding is None:
                raise ApiError(409, "INVALID_TRANSITION", problem="얼굴 자료가 지워졌어요. 사진을 다시 올려 주세요.")
        if child_id is not None and any(f["id"] != face_id and f["child_id"] == child_id for f in rows):
            raise ApiError(409, "INVALID_TRANSITION", problem="이 사진에 이미 붙은 아이예요.")
        before = face["child_id"]
        face.update(child_id=child_id, decision="auto" if child_id else "unknown", candidates=[],
                    embedding=embedding, decided_by=user.id, decided_at=store.now())
        state = store.state()
        state.face_gallery = {key: g for key, g in state.face_gallery.items() if g["source_face_id"] != face_id}
        if child_id is not None:
            key = uuid4()
            state.face_gallery[key] = {"id": key, "org_id": user.org_id, "child_id": child_id,
                                       "embedding": face["embedding"], "source": "confirmed", "source_face_id": face_id}
        unsettled = rules.has_unsettled_faces(rows)
        sent_count = None
        if photo["status"] == "published":  # 보낸 뒤 고치면 그 사진만 다시 정해요.
            initial_audience = initial_sent_audience(user.org_id, photo_id) if unsettled else None
            photo["sent_audience"] = rules.update_sent_audience(
                photo, rows, children,
                before_child_id=before, added_child_id=child_id,
                initial_sent_audience=initial_audience,
            )
            sent_count = len(photo["sent_audience"]) if photo["sent_audience"] is not None else None
        record(user, "class_photo_face_decided", photo_id=str(photo_id), face_id=str(face_id),
               before=str(before) if before else None, child_id=str(child_id) if child_id else None)
        forget(user.org_id)
        return {
            "photo_id": photo_id,
            "face_id": face_id,
            "child_id": child_id,
            "sent_audience_count": sent_count,
            "has_unsettled_faces": unsettled,
            "sent_in_note": str(photo_id) in sent_note_cover_ids(user.org_id, photo["classroom_id"], photo["taken_on"]),
            "remaining_copies": remaining_copies(photo, user.id),
        }


def confirm_no_children(user, photo_id, confirmed):
    with store._lock:
        photo = checked(user, photo_id, teacher=True)
        rules.check_no_children(photo, faces_of(photo_id))
        record(user, "class_photo_face_decided", photo_id=str(photo_id), no_children=confirmed)


def set_children(user, photo_id, child_ids):
    with store._lock:
        photo = checked(user, photo_id, teacher=True)
        rows = faces_of(photo_id)
        rules.check_children_tag(photo, rows)
        children, consented = context(user.org_id)
        for child_id in child_ids:
            rules.check_child(child_id, photo, children, consented)
        state = store.state()
        for face in rows:
            if rules.picked_by_teacher(face):
                state.class_photo_faces.pop(face["id"])
        now = store.now()
        for key in rules.faces_to_settle(rows, child_ids):
            state.class_photo_faces[key].update(decided_by=user.id if child_ids else None, decided_at=now if child_ids else None)
        state.class_photo_faces.update((f["id"], f) for f in rules.teacher_tags(photo, child_ids, user.id, now))
        record(user, "class_photo_face_decided", photo_id=str(photo_id), no_children=False,
               child_ids=[str(c) for c in dict.fromkeys(child_ids)])


def photo_send_check(org_id, classroom_id):
    state = store.state()
    children, face_consented = context(org_id)
    guardians = {uid for org, uid, item, version in state.consents
                 if (org, item, version) == (org_id, "ai_processing", CONSENT_VERSION)
                 and (org, uid, "child_info", version) in state.consents}
    ai_children = {key for key, child in children.items() if guardians.intersection(child["guardian_ids"])}
    gallery = {g["child_id"] for g in state.face_gallery.values() if g["org_id"] == org_id}
    return rules.photo_send_check(classroom_id, children, face_consented, ai_children, gallery,
                                  store.teachers_of(org_id), empty_by(org_id))


def empty_by(org_id):
    latest = {e.detail["photo_id"]: e for e in store.state().events
              if e.org_id == org_id and e.action == "class_photo_face_decided" and e.actor_type == "user"
              and e.actor_id is not None and "no_children" in e.detail}
    return {key: e.actor_id for key, e in latest.items() if e.detail["no_children"] is True}


def publish(user, classroom_id, taken_on, photo_ids):
    with store._lock:
        check_access(user, classroom_id)
        photos = [checked(user, key, teacher=True) for key in photo_ids]
        for photo in photos:
            if photo["classroom_id"] != classroom_id or photo["taken_on"] != taken_on:
                raise ApiError(404, "NOT_FOUND")
            if photo["status"] in ("processing", "failed"):
                raise ApiError(409, "INVALID_TRANSITION")
        children, face_consented = context(user.org_id)
        gallery = {g["child_id"] for g in store.state().face_gallery.values() if g["org_id"] == user.org_id}
        rules.check_publish_faces(photos, [f for p in photos for f in faces_of(p["id"])], children,
                                  face_consented, gallery, store.teachers_of(user.org_id))
        if any(rules.nobody_left(rows, rules.hidden_children(rows, children, face_consented))
               for rows in (faces_of(p["id"]) for p in photos)):
            raise ApiError(409, "INVALID_TRANSITION")
        sent = []
        for photo in photos:  # 받는 아이는 보낼 때 정해 두고, 이미 보낸 사진은 다시 정하지 않아요.
            if photo["status"] != "published":
                photo.update(status="published", published_by=user.id, published_at=store.now(),
                             sent_audience=rules.decide_audience(photo, faces_of(photo["id"]), children))
                sent.append(photo)
        sent_audiences = {
            str(photo["id"]): ([str(c) for c in photo["sent_audience"]] if photo["sent_audience"] is not None else None)
            for photo in sent
        }
        record(
            user, "class_photo_published",
            photo_ids=[str(p) for p in photo_ids],
            **({"sent_audiences": sent_audiences} if sent_audiences else {}),
        )
        return {"photo_ids": photo_ids}


def remove(user, photo_id):
    with store._lock:
        photo = store.state().class_photos.get(photo_id)
        if photo is None or photo["org_id"] != user.org_id:
            raise ApiError(404, "NOT_FOUND")
        check_access(user, photo["classroom_id"])
        if photo["status"] != "removed":
            record(user, "photo_scope_changed", photo_id=str(photo_id), removed=True, before=photo["status"])
            photo["status"] = "removed"


def parent_list(user):
    with store._lock:
        children, consented = context(user.org_id)
        rows = sorted((p for p in store.state().class_photos.values() if p["org_id"] == user.org_id),
                      key=lambda p: (p["taken_on"], p["created_at"]), reverse=True)
        items = []
        for p in rows:
            f = faces_of(p["id"])
            mine = rules.received_children(user, p, f, children, rules.hidden_children(f, children, consented))
            if mine:
                items.append(rules.photo_view(p, parent=True, child_ids=mine))
        return {"items": items}


def file(user, photo_id):
    with store._lock:
        photo = checked(user, photo_id)
        children, consented = context(user.org_id)
        rows = faces_of(photo_id)
        hidden = rules.hidden_children(rows, children, consented) if user.role == "parent" else set()
        if not config.settings.optional_features or (
                user.role == "parent" and not rules.can_receive(user, photo, rows, children, hidden)):
            allowed = False
            for note in store.state().notes.values():
                child = children.get(note.child_id)
                if note.org_id != user.org_id or note.status != "sent":
                    continue
                if user.role == "parent" and (child is None or user.id not in child["guardian_ids"]):
                    continue
                entry = store.state().note_inputs[note.input_id]
                shown = {**photo, "hidden": hidden, "audience": rules.audience(photo, rows, children, hidden)}
                if note_activities.note_photos(entry.activity_items, [shown], note.org_id,
                                               entry.classroom_id, note.note_date, note.child_id):
                    allowed = True
                    break
            if not allowed:
                raise ApiError(404, "NOT_FOUND")
        return dict(photo)


def clear_faces(child_id):
    with store._lock:
        state = store.state()
        child = state.children[child_id]
        state.face_gallery = {key: g for key, g in state.face_gallery.items() if g["child_id"] != child_id}
        for face in state.class_photo_faces.values():
            if face["child_id"] == child_id:
                if face.get("feed_photo_id") in state.feed_photos:
                    photo = state.feed_photos[face["feed_photo_id"]]
                    photo["child_ids"] = [c for c in photo["child_ids"] if c != child_id]
                face.update(child_id=None, decision="unknown", candidates=[], embedding=None,
                            decided_by=None, decided_at=store.now())
            face["candidates"] = [c for c in face["candidates"] if c["child_id"] != str(child_id)]
        forget(child.org_id)


def withdraw(child_id):
    with store._lock:
        clear_faces(child_id)
        child = store.state().children[child_id]
        child.guardian_ids = []
        store.add_event(None, "photo_scope_changed", org_id=child.org_id, child_id=str(child_id), withdrawn=True)
