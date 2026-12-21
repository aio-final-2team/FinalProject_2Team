"""교사가 하루 사진을 올리면 아이별 사진과 확인할 얼굴을 나눠요. 가정에는 승인한 사진만 줘요."""

from functools import lru_cache
import json
from uuid import UUID, uuid4

import numpy as np
from PIL import Image, UnidentifiedImageError
from io import BytesIO

from agents.photos import audit, faces, quality
from agents.photos.decide import decide
from app.core.constants import FACE_EMBEDDING_BYTES
from app.core.errors import ApiError
from app.core.field_crypto import decrypt_bytes, encrypt_bytes


def pack(embedding):
    return np.asarray(embedding, dtype="<f4").tobytes()


def unpack(embedding):
    return np.frombuffer(embedding, dtype="<f4").astype(float)


def seal_embedding(value, *, table):
    """512차원 float32 원본을 저장할 컬럼의 AAD로 묶어요. NULL은 그대로 둬요."""
    if value is None:
        return None
    if len(value) != FACE_EMBEDDING_BYTES:
        raise ValueError("얼굴 특징값은 512차원 float32여야 해요")
    return encrypt_bytes(bytes(value), field=f"{table}.embedding")


def open_embedding(value, *, table):
    if value is None:
        return None
    plain = decrypt_bytes(bytes(value), field=f"{table}.embedding")
    if len(plain) != FACE_EMBEDDING_BYTES:
        raise ValueError("얼굴 특징값은 512차원 float32여야 해요")
    return plain


def stored_face(face):
    """분석 결과의 원본과 저장한 암호문을 구분해 이중 암호화를 막아요."""
    return {**face, "embedding": seal_embedding(face["embedding"], table="class_photo_faces")}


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


def detect(data):
    """흐림 점수와 얼굴 찾기. 가장 무거운 일이라 원 잠금 밖에서 먼저 불러요."""
    return quality.blur_score(data), faces.detect(data)


def analyze(photo, data, gallery_rows, children, consented, detected=None):
    gallery = {}
    for row in gallery_rows:
        if row["child_id"] in consented:
            gallery.setdefault(row["child_id"], []).append(unpack(open_embedding(row["embedding"], table="face_gallery")))
    score, found = detected if detected is not None else detect(data)
    rows = decide(found, photo["org_id"], gallery,
                  [c for c, row in children.items() if photo["classroom_id"] is None
                   or row["classroom_id"] == photo["classroom_id"]], consented)
    return score, [kept({"id": uuid4(), "photo_id": photo["id"], "org_id": photo["org_id"],
                         "box": row["face"].box, "det": row["face"].det, "embedding": pack(row["face"].emb),
                         "decision": row["decision"], "child_id": row["child_id"],
                         "bands": row.get("bands"),
                         "candidates": [{**c, "child_id": str(c["child_id"])} for c in row["candidates"]],
                         "decided_by": None, "decided_at": None}) for row in rows]


def kept(face):
    """동의한 아이로 정해진 얼굴에만 특징값을 남겨요. 후보만 있거나 모르는 얼굴은 저장하지 않아요."""
    if face["child_id"] is None:
        face["embedding"] = None
    return face


def overlap(a, b):
    width, height = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    return width * height / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - width * height)


def erased(face):
    """퇴소·탈퇴·동의 철회로 지운 얼굴이에요(정한 사람 없이 정한 시각만 있어요). 다시 읽지 않아요."""
    return face["embedding"] is None and face["decided_at"] is not None and face["decided_by"] is None


def face_embedding(data, box):
    """특징값을 남기지 않은 얼굴을 선생님이나 보호자가 아이로 정할 때, 사진에서 그 자리의 얼굴만 다시 읽어요."""
    found = max(faces.detect(data), key=lambda face: overlap(face.box, box), default=None)
    score = overlap(found.box, box) if found is not None else None
    result = pack(found.emb) if score is not None and score >= 0.5 else None
    audit.reread(score, None if result else "missing" if found is None else "low_overlap")
    return result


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


def eligible(child_id, photo, children, consented):
    return (child_id in children and child_id in consented
            and children[child_id]["classroom_id"] == photo["classroom_id"])


def check_child(child_id, photo, children, consented):
    if child_id is not None and not eligible(child_id, photo, children, consented):
        raise ApiError(422, "VALIDATION_FAILED", field="child_id", problem="얼굴 찾기에 동의한 우리 반 아이만 정할 수 있어요.")
