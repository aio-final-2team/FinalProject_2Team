"""DB 판과 같은 정리 규칙을 쓰고, 확인한 얼굴도 원별 메모리에 남겨요."""

from uuid import uuid4
import logging

from agents.photos.org_model import forget
from agents.photos.quality import BLUR_THRESHOLD
from app.core import class_photos as rules, config, media, note_activities
from app.core.constants import CONSENT_VERSION, PHOTO_AI_CONSENTS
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


def create(user, classroom_id, taken_on, uploads):
    with store._lock:
        check_access(user, classroom_id)
        photos = []
        try:
            for data, metadata, _ in uploads:
                photos.append({"id": uuid4(), "org_id": user.org_id, "classroom_id": classroom_id,
                               "uploaded_by": user.id, "taken_on": taken_on, "status": "processing", **metadata,
                               "storage_path": media.save(data, metadata, field="media.class_photo", mock=True), "blur_score": None,
                               "published_by": None, "published_at": None, "created_at": store.now()})
        except Exception:
            for photo in photos:
                media.remove(photo["storage_path"])
            raise
        store.state().class_photos.update((p["id"], p) for p in photos)
        record(user, "class_photo_uploaded", photo_ids=[str(p["id"]) for p in photos])
        return [rules.photo_view(p) for p in photos]


def _authorize(photo, user=None):
    from app.mock import consents
    user = store.get_member(user.id if user else photo["uploaded_by"])
    if not user or not user.is_active or user.org_id != photo["org_id"]:
        raise PermissionError("업로더 권한이 만료됐어요")
    check_access(user, photo["classroom_id"])
    children, consented = context(photo["org_id"])
    if config.settings.agent_design == "legacy":
        return children, consented
    state = store.state()
    agreed = {uid for uid, guardian in state.users.items() if guardian.org_id == user.org_id
              and PHOTO_AI_CONSENTS <= consents._agreed(guardian).keys()}
    if not consents.get(user)["complete"] or any(
            c.guardian_ids and not agreed.intersection(c.guardian_ids) for c in state.children.values()
            if c.org_id == user.org_id and c.classroom_id == photo["classroom_id"]):
        raise ApiError(403, "CONSENT_REQUIRED")
    return children, consented


def run(photo_id):
    with store._lock:
        state = store.state()
        photo = state.class_photos.get(photo_id)
        if photo is None or photo["status"] != "processing":
            return
        try:
            children, consented = _authorize(photo)
        except (ApiError, PermissionError):
            # DB와 같이 processing을 유지해 권한 회복 뒤 다시 정리할 수 있어요.
            return
        gallery = [g for g in state.face_gallery.values() if g["org_id"] == photo["org_id"]]
        try:
            score, faces = rules.analyze(photo, media.read(photo["storage_path"], field="media.class_photo"), gallery, children, consented)
        except Exception as error:
            logging.getLogger(__name__).error("사진 정리 실패 photo_id=%s error_type=%s", photo_id, type(error).__name__, exc_info=(type(error), None, None))
            return
        state.class_photo_faces.update((f["id"], rules.stored_face(f)) for f in faces)
        photo.update(blur_score=score, status="blurry" if score < BLUR_THRESHOLD else "ready")


def day(user, classroom_id, taken_on):
    with store._lock:
        check_access(user, classroom_id)
        rows = [p for p in store.state().class_photos.values() if p["org_id"] == user.org_id
                and p["classroom_id"] == classroom_id and p["taken_on"] == taken_on and p["status"] != "removed"]
        return rules.day_view(rows, [f for p in rows for f in faces_of(p["id"])])


def assign(user, photo_id, face_id, child_id):
    with store._lock:
        photo = checked(user, photo_id, teacher=True)
        children, consented = context(user.org_id)
        rules.check_child(child_id, photo, children, consented)
        if child_id is not None:
            _authorize(photo, user)
        rows = faces_of(photo_id)
        face = next((f for f in rows if f["id"] == face_id), None)
        if face is None:
            raise ApiError(404, "NOT_FOUND")
        # 아이를 정하면 그 얼굴의 특징값을 남기고(없으면 사진에서 다시 읽어요), 정한 것을 풀면 지워요.
        embedding = None
        if child_id is not None:
            embedding = rules.open_embedding(face["embedding"], table="class_photo_faces")
            if embedding is None and not rules.erased(face):
                try:
                    embedding = rules.face_embedding(media.read(photo["storage_path"], field="media.class_photo"), face["box"])
                except OSError:
                    embedding = None
            if embedding is None:
                raise ApiError(409, "INVALID_TRANSITION", problem="얼굴 자료가 지워졌어요. 사진을 다시 올려 주세요.")
        if child_id is not None and any(f["id"] != face_id and f["child_id"] == child_id for f in rows):
            raise ApiError(409, "INVALID_TRANSITION", problem="이 사진에 이미 붙은 아이예요.")
        before = face["child_id"]
        face.update(child_id=child_id, decision="auto" if child_id else "unknown", candidates=[],
                    embedding=rules.seal_embedding(embedding, table="class_photo_faces"), decided_by=user.id, decided_at=store.now())
        state = store.state()
        state.face_gallery = {key: g for key, g in state.face_gallery.items() if g["source_face_id"] != face_id}
        if child_id is not None:
            key = uuid4()
            state.face_gallery[key] = {"id": key, "org_id": user.org_id, "child_id": child_id,
                                       "embedding": rules.seal_embedding(embedding, table="face_gallery"), "source": "confirmed", "source_face_id": face_id}
        record(user, "class_photo_face_decided", photo_id=str(photo_id), face_id=str(face_id),
               before=str(before) if before else None, child_id=str(child_id) if child_id else None)
        forget(user.org_id)
        return {"photo_id": photo_id, "face_id": face_id, "child_id": child_id}


def publish(user, classroom_id, taken_on, photo_ids):
    with store._lock:
        check_access(user, classroom_id)
        photos = [checked(user, key, teacher=True) for key in photo_ids]
        for photo in photos:
            if photo["classroom_id"] != classroom_id or photo["taken_on"] != taken_on:
                raise ApiError(404, "NOT_FOUND")
            if photo["status"] == "processing":
                raise ApiError(409, "INVALID_TRANSITION")
        for photo in photos:
            if photo["status"] != "published":
                photo.update(status="published", published_by=user.id, published_at=store.now())
        record(user, "class_photo_published", photo_ids=[str(p) for p in photo_ids])
        return {"photo_ids": photo_ids}


def parent_list(user):
    with store._lock:
        children, _ = context(user.org_id)
        rows = sorted((p for p in store.state().class_photos.values() if p["org_id"] == user.org_id),
                      key=lambda p: (p["taken_on"], p["created_at"]), reverse=True)
        return {"items": [rules.photo_view(p, parent=True) for p in rows
                          if rules.can_receive(user, p, faces_of(p["id"]), children)]}


def file(user, photo_id):
    with store._lock:
        photo = checked(user, photo_id)
        children, _ = context(user.org_id)
        rows = faces_of(photo_id)
        if not config.settings.optional_features or (user.role == "parent" and not rules.can_receive(user, photo, rows, children)):
            allowed = False
            for note in store.state().notes.values():
                child = children.get(note.child_id)
                if note.org_id != user.org_id or note.status != "sent":
                    continue
                if user.role == "parent" and (child is None or user.id not in child["guardian_ids"]):
                    continue
                entry = store.state().note_inputs[note.input_id]
                if note_activities.note_photos(entry.activity_items, [photo], note.org_id,
                                               entry.classroom_id, note.note_date):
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
