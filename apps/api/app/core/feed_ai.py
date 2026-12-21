"""보호자가 사진을 올리면 얼굴을 붙이고, 애매하면 해당 가정에만 확인을 부탁해요."""

from uuid import UUID

from agents.photos import quality
from app.core import class_photos, media
from app.core.errors import ApiError


def groups(uploads):
    for data, _, _ in uploads:
        class_photos.validate_image(data)
    return quality.similar_groups([data for data, _, _ in uploads])


def analyze(user, post, photo, data, tags, gallery, children, consented, detected=None):
    classes = {post["classroom_id"]} if post["lane"] == "class" else {
        c["classroom_id"] for c in children.values() if user.id in c["guardian_ids"]}
    scoped = {key: c for key, c in children.items() if c["classroom_id"] in classes}
    score, faces = class_photos.analyze({**photo, "classroom_id": None}, data, gallery, scoped, consented, detected)
    # 직접 표시했으면 그 목록을 우선해요. 다른 아이로 추측한 얼굴은 미확인으로 남겨요.
    for face in faces:
        if tags and face["child_id"] not in tags and face["decision"] == "auto":
            face.update(child_id=None, decision="unknown", candidates=[])
    tagged = list(tags) if tags else [f["child_id"] for f in faces if f["child_id"]]
    for face in faces:
        if face["decision"] == "ambiguous":
            face["candidates"] = [c for c in face["candidates"] if UUID(c["child_id"]) not in tagged]
        class_photos.kept(face)
    return {**photo, "blur_score": score, "faces": faces, "child_ids": tagged}


def candidate(face, children, consented):
    if face["decision"] == "ambiguous" and face["candidates"]:
        child = UUID(face["candidates"][0]["child_id"])
        if child in children and child in consented:
            return child
    return None


def review(user, photo, children, consented):
    return [{"face_id": f["id"], "box": f["box"], "child_id": child,
             "percent": f["candidates"][0]["percent"]} for f in photo.get("faces", [])
            if (child := candidate(f, children, consented)) and user.role == "parent"
            and user.id in children[child]["guardian_ids"]]


def confirm(user, photo, face_id, confirmed, children, consented, prepared=None):
    if user.role != "parent":
        raise ApiError(403, "FORBIDDEN_ROLE")
    face = next((f for f in photo.get("faces", []) if f["id"] == face_id), None)
    if face is None:
        raise ApiError(404, "NOT_FOUND")
    child = candidate(face, children, consented)
    if child is None or user.id not in children[child]["guardian_ids"]:
        raise ApiError(403, "FORBIDDEN")
    face = dict(face)
    if confirmed:
        if child in photo["child_ids"] or class_photos.erased(face):
            raise ApiError(409, "INVALID_TRANSITION")
        if prepared is not None:
            if prepared["child_id"] != child:
                raise ApiError(409, "INVALID_TRANSITION")
            face["embedding"] = prepared["embedding"]
        elif face["embedding"] is not None:
            face["embedding"] = class_photos.open_embedding(face["embedding"], table="class_photo_faces")
        else:
            try:
                face["embedding"] = class_photos.face_embedding(media.read(photo["storage_path"], field="media.feed_photo"), face["box"])
            except OSError:
                raise ApiError(409, "INVALID_TRANSITION") from None
            if face["embedding"] is None:
                raise ApiError(409, "INVALID_TRANSITION")
        face.update(child_id=child, decision="auto", candidates=[])
    else:
        face["candidates"] = face["candidates"][1:]
        face["decision"] = "ambiguous" if face["candidates"] else "unknown"
    face["decided_by"] = user.id
    return class_photos.kept(face)
