"""교사가 하루 사진을 올리면 아이별 사진과 확인할 얼굴을 나눠요. 가정에는 승인한 사진만 줘요."""

from functools import lru_cache
import json
from uuid import UUID, uuid4

import numpy as np
from PIL import Image, UnidentifiedImageError
from io import BytesIO

from agents.photos import faces, quality
from agents.photos.decide import decide
from app.core.errors import ApiError


def pack(embedding):
    return np.asarray(embedding, dtype="<f4").tobytes()


def unpack(embedding):
    return np.frombuffer(embedding, dtype="<f4").astype(float)


@lru_cache(maxsize=1)
def seed_gallery():
    rows = []
    manifest = json.loads((faces.FIXTURE_DIR / "manifest.json").read_text())
    for child in manifest["children"]:
        profile = faces.FIXTURE_DIR.parent / "kg-demo-01" / "profile_photos" / f"{child['child_id']}.jpg"
        for source, path in (("profile", profile), ("side", faces.FIXTURE_DIR / "faces" / f"{child['key']}_side.jpg")):
            found = faces.fixture_faces(path.read_bytes()) if path.is_file() else []
            if found:
                face = max(found, key=lambda f: (f.box[2] - f.box[0]) * (f.box[3] - f.box[1]))
                rows.append((UUID(child["child_id"]), source, pack(face.emb)))
    return rows


def validate_image(data):
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        raise ApiError(422, "VALIDATION_FAILED", field="files", problem="읽을 수 있는 사진을 올려 주세요.") from None


def analyze(photo, data, gallery_rows, children, consented):
    gallery = {}
    for row in gallery_rows:
        if row["child_id"] in consented:
            gallery.setdefault(row["child_id"], []).append(unpack(row["embedding"]))
    score = quality.blur_score(data)
    found = faces.detect(data)
    rows = decide(found, photo["org_id"], gallery,
                  [c for c, row in children.items() if photo["classroom_id"] is None
                   or row["classroom_id"] == photo["classroom_id"]], consented)
    return score, [{"id": uuid4(), "photo_id": photo["id"], "org_id": photo["org_id"],
                    "box": row["face"].box, "det": row["face"].det, "embedding": pack(row["face"].emb),
                    "decision": row["decision"], "child_id": row["child_id"],
                    "candidates": [{**c, "child_id": str(c["child_id"])} for c in row["candidates"]],
                    "decided_by": None, "decided_at": None} for row in rows]


def photo_view(photo, face_rows=(), *, parent=False):
    view = {key: photo[key] for key in ("id", "classroom_id", "taken_on", "status", "media_type", "size_bytes", "blur_score")}
    view["file_url"] = f"/api/v1/class-photos/{photo['id']}/file"
    if not parent:
        view["faces"] = [{key: face[key] for key in ("id", "box", "det", "decision", "child_id", "candidates",
                                                   "decided_by", "decided_at")} for face in face_rows]
    return view


def day_view(photos, face_rows):
    items = [photo_view(p, [f for f in face_rows if f["photo_id"] == p["id"]]) for p in photos]
    groups, review, unclassified = {}, [], []
    for photo in items:
        tagged = {f["child_id"] for f in photo["faces"] if f["child_id"]}
        for child in sorted(tagged, key=str):
            groups.setdefault(child, []).append(photo["id"])
        review.extend({"photo_id": photo["id"], **f} for f in photo["faces"] if f["decision"] == "ambiguous")
        if not tagged and not any(f["decision"] == "ambiguous" for f in photo["faces"]):
            unclassified.append(photo["id"])
    return {"items": items, "children": [{"child_id": c, "photo_ids": ids} for c, ids in groups.items()],
            "blurry": [p["id"] for p in items if p["status"] == "blurry"], "review": review,
            "unclassified": unclassified}


def can_receive(user, photo, face_rows, children):
    return photo["status"] == "published" and any(
        f["child_id"] in children and user.id in children[f["child_id"]]["guardian_ids"] for f in face_rows)


def mask_boxes(user, photo, face_rows, children):
    own_classes = {c["classroom_id"] for c in children.values() if user.id in c["guardian_ids"]}
    boxes = []
    for face in face_rows:
        child = children.get(face["child_id"])
        if child is None or not (user.id in child["guardian_ids"] or child["photo_scope"] == "org"
                or (child["photo_scope"] == "class" and child["classroom_id"] in own_classes)):
            boxes.append(face["box"])
    return boxes


def check_child(child_id, photo, children, consented):
    if child_id is not None and (child_id not in children or child_id not in consented
            or children[child_id]["classroom_id"] != photo["classroom_id"]):
        raise ApiError(422, "VALIDATION_FAILED", field="child_id", problem="얼굴 찾기에 동의한 우리 반 아이만 정할 수 있어요.")
