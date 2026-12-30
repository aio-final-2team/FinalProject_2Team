"""교사가 하루 사진을 올리면 아이별 사진과 확인할 얼굴을 나눠요. 가정에는 승인한 사진만 줘요."""

from functools import lru_cache
from uuid import UUID, uuid4

import numpy as np
from PIL import Image, UnidentifiedImageError
from io import BytesIO

from agents.photos import audit, faces, quality
from agents.photos.decide import decide
from app.core.errors import ApiError
from app.core.media import same_file_key


def pack(embedding):
    return np.asarray(embedding, dtype="<f4").tobytes()


def unpack(embedding):
    return np.frombuffer(embedding, dtype="<f4").astype(float)


@lru_cache(maxsize=1)
def seed_gallery():
    rows = []
    manifest = faces.fixture_manifest()
    sides = {row["children"][0]["child_id"]: faces.FIXTURE_DIR / row["file"]
             for row in manifest["photos"] if row["kind"] == "face_side"}
    for child in manifest["children"]:
        profile = faces.FIXTURE_DIR.parent / "kg-demo-01" / "profile_photos" / f"{child['child_id']}.jpg"
        for source, path in (("profile", profile), ("side", sides[child["child_id"]])):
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


def opened(data, half=None):
    """크기를 정하지 않으면 정리할 때 쓰는 크기로 풀어요. 큰 사진은 절반 크기예요."""
    photo = quality.Photo(data)
    if faces.real():
        faces.decode(photo, half=faces.big(photo) if half is None else half)
    return photo


def detect(data):
    """흐림 점수와 얼굴 찾기. 가장 무거운 일이라 원 잠금 밖에서 먼저 불러요."""
    photo = opened(data)
    return quality.blur_score(photo), faces.detect(photo)


def analyze(photo, data, gallery_rows, children, consented, detected=None):
    gallery = {}
    for row in gallery_rows:
        if row["child_id"] in consented:
            gallery.setdefault(row["child_id"], []).append(unpack(row["embedding"]))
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
    """특징값을 남기지 않은 얼굴을 선생님이나 보호자가 아이로 정할 때, 사진에서 그 자리의 얼굴만 다시 읽어요.
    지금 정리하는 크기로 먼저 찾고, 없으면 다른 크기로 찾아요. 크기에 따라 찾히는 얼굴이 조금 다르고,
    PHOTO_HALF_OVER를 바꾸기 전에 정리한 사진도 있어요."""
    half = None
    for _ in range(2):
        photo = opened(data, half)
        found = max(faces.detect(photo), key=lambda face: overlap(face.box, box), default=None)
        score = overlap(found.box, box) if found is not None else None
        result = pack(found.emb) if score is not None and score >= 0.5 else None
        if result:
            break
        half = photo.times == 1
    audit.reread(score, None if result else "missing" if found is None else "low_overlap")
    return result


def photo_view(photo, face_rows=(), *, parent=False, child_ids=None, sent_in_note=False):
    view = {key: photo[key] for key in ("id", "classroom_id", "taken_on", "status", "media_type", "size_bytes", "blur_score")}
    view["file_url"] = f"/api/v1/class-photos/{photo['id']}/file"
    view["same_file_key"] = same_file_key(photo)
    if parent:
        if child_ids is not None:
            view["child_ids"] = list(child_ids)
    else:
        view["faces"] = [{key: face[key] for key in ("id", "box", "det", "decision", "child_id", "candidates",
                                                   "decided_by", "decided_at")} for face in face_rows]
        view["sent_in_note"] = bool(sent_in_note)
    return view


def day_view(photos, face_rows, empty=(), *, sent_note_ids=()):
    note_set = set(map(str, sent_note_ids))
    items = [photo_view(p, [f for f in face_rows if f["photo_id"] == p["id"]],
                        sent_in_note=str(p["id"]) in note_set) for p in photos]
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
            "unclassified": unclassified,
            "no_children": [p["id"] for p in items if not p["faces"] and str(p["id"]) in set(map(str, empty))]}


def check_no_children(photo, face_rows):
    if photo["status"] in ("processing", "failed") or face_rows:
        raise ApiError(409, "INVALID_TRANSITION", problem="정리가 끝나고 얼굴을 찾지 못한 사진만 확인할 수 있어요.")


# 얼굴을 못 찾은 사진에 선생님이 고른 아이예요. 얼굴 자리 없이(상자 0) 얼굴 표에 넣어서
# 가정에 보내기·알림·동의 철회·퇴소 지우기가 얼굴로 찾은 아이와 같은 길을 타요.
NO_BOX = [0, 0, 0, 0]


def picked_by_teacher(face):
    return face["det"] == 0 and list(face["box"]) == NO_BOX


def check_children_tag(photo, face_rows):
    """사진 AI가 아이를 찾았거나 확인할 얼굴이 남은 사진에는 손으로 더하지 않아요. 그 얼굴에서 정해요."""
    if photo["status"] not in ("ready", "blurry") or any(
            not picked_by_teacher(f) and (f["child_id"] or f["decision"] == "ambiguous") for f in face_rows):
        raise ApiError(409, "INVALID_TRANSITION", problem="사진 속 얼굴에서 아이를 정해 주세요.")


def teacher_tags(photo, child_ids, user_id, now):
    return [{"id": uuid4(), "org_id": photo["org_id"], "photo_id": photo["id"], "box": NO_BOX, "det": 0.0,
             "embedding": None, "decision": "auto", "candidates": [], "child_id": child,
             "decided_by": user_id, "decided_at": now} for child in dict.fromkeys(child_ids)]


def faces_to_settle(face_rows, child_ids):
    """사진의 아이를 손으로 고르면 아무도 정하지 않은 모르는 얼굴도 선생님이 본 것으로 남겨요(고른 아이 집에만 가요).
    고른 아이를 모두 떼면 답을 거둔 것이라, 선생님이 정한 모르는 얼굴을 다시 아무도 정하지 않은 얼굴로 돌려요."""
    return [f["id"] for f in face_rows if f["child_id"] is None and not erased(f)
            and (f["decided_by"] is None) == bool(child_ids)]


def automatic_tags_trusted(roster, eligible, gallery_children):
    return roster == eligible and roster.issubset(gallery_children)


def classroom_teacher_ids(classroom_id, teachers):
    return {t["id"] for t in teachers if any(str(c["id"]) == str(classroom_id) for c in t["classrooms"])}


def teacher_decided(face, teacher_ids):
    return face.get("decided_by") in teacher_ids


def check_publish_faces(photos, face_rows, children, face_consented, gallery_children, teachers):
    """기준 얼굴이 빠진 반의 자동 표시와 애매한 얼굴은 담당 교사가 먼저 정해요."""
    blocked = []
    references = set(face_consented).intersection(gallery_children)
    for photo in photos:
        if photo["status"] == "published":
            continue
        roster = {key for key, child in children.items() if child["classroom_id"] == photo["classroom_id"]}
        trusted = automatic_tags_trusted(roster, roster.intersection(face_consented), gallery_children)
        teacher_ids = classroom_teacher_ids(photo["classroom_id"], teachers)
        for face in face_rows:
            if face["photo_id"] != photo["id"] or teacher_decided(face, teacher_ids):
                continue
            linked = {UUID(str(c["child_id"])) for c in face["candidates"]}
            if face["child_id"] is not None:
                linked.add(face["child_id"])
            if linked - references:
                reason = "FACE_REFERENCE_MISSING"
            elif face["decision"] == "ambiguous" or (face["child_id"] is not None and not trusted):
                reason = "FACE_AUTO_UNCERTAIN"
            else:
                continue
            blocked.append(dict(photo_id=photo["id"], face_id=face["id"], reason=reason))
    if blocked:
        raise ApiError(409, "INVALID_TRANSITION", "확인할 얼굴이 남아 있어요. 사진 속 아이를 먼저 확인해 주세요.", faces=blocked)


def can_send_to_ai(faces, consented_children, *, classroom_children=(), gallery_children=(),
                   face_consented=(), teacher_ids=(), no_children_confirmed=False):
    """자동 표시는 우리 반 전원이 후보이고 전송에 동의했을 때만 믿어요."""
    faces = list(faces)
    if not faces:
        return no_children_confirmed is True
    roster = set(classroom_children)
    eligible = roster.intersection(face_consented, consented_children)
    if any(f["child_id"] is None or f["child_id"] not in eligible for f in faces):
        return False
    if automatic_tags_trusted(roster, eligible, gallery_children):
        return True
    return all(teacher_decided(f, teacher_ids) for f in faces)


def photo_send_check(classroom_id, children, face_consented, ai_children, gallery_children, teachers, empty_by):
    """같은 반의 사진 묶음에 현재 명부·동의와 담당 교사를 한 번만 준비해요."""
    roster = {key for key, child in children.items() if child["classroom_id"] == classroom_id}
    teacher_ids = classroom_teacher_ids(classroom_id, teachers)

    def allowed(photo_id, faces):
        return can_send_to_ai(faces, ai_children, classroom_children=roster, gallery_children=gallery_children,
                              face_consented=face_consented, teacher_ids=teacher_ids,
                              no_children_confirmed=empty_by.get(str(photo_id)) in teacher_ids)

    return allowed


def hidden_children(face_rows, children, consented):
    """이 사진을 보여 주지 않을 아이예요. 그 아이의 얼굴 동의만 보고, 같이 찍힌 다른 아이는 따지지 않아요.
    이름표까지 지운 얼굴은 누구였는지 알 수 없어서, 얼굴 동의가 없는 아이는 모두 넣어요."""
    tagged = {f["child_id"] for f in face_rows if f["child_id"]}
    return (set(children) if any(erased(f) for f in face_rows) else tagged) - set(consented)


def nobody_left(face_rows, hidden):
    """사진 속 아이가 모두 퇴소·탈퇴·철회해서 받을 집이 남지 않은 사진이에요."""
    tagged = {f["child_id"] for f in face_rows if f["child_id"]}
    return not tagged - hidden and (bool(tagged) or any(erased(f) for f in face_rows))


def has_unsettled_faces(face_rows):
    """아무도 정하지 않은 '모르는 얼굴'이 남아 있는지 봐요."""
    return any(f["child_id"] is None and f.get("decided_by") is None and f.get("decided_at") is None for f in face_rows)


def decide_audience(photo, face_rows, children):
    """보낼 때 정해 저장하는 받는 아이예요(`sent_audience`). 얼굴을 모두 알아봤으면 나온 아이만, 하나라도 못 알아봤으면
    그 반 모든 아이예요(지혜 12/24). 못 알아본 얼굴 = 아무도 정하지 않은 얼굴이에요. 선생님이 '반 아이 아님'으로 정한 얼굴과
    퇴소·철회로 지운 얼굴은 넓히지 않아요(잘못 붙은 이름을 고치면 반 전체로 퍼지면 안 돼요). 넓힐 때도 그 반 아이만 넣어요.
    얼굴이 없는 사진은 None(아이별로 가르지 않음)이에요."""
    if not face_rows:
        return None
    shown = {f["child_id"] for f in face_rows if f["child_id"]}
    if has_unsettled_faces(face_rows):
        shown |= {key for key, child in children.items() if child["classroom_id"] == photo["classroom_id"]
                  and not child.get("withdrawn_at")}
    return sorted(key for key in shown if key in children)


def update_sent_audience(
    photo,
    face_rows,
    children,
    *,
    before_child_id=None,
    added_child_id=None,
    initial_sent_audience=None,
):
    """이미 보낸 사진의 얼굴 하나를 바꾼 뒤 받는 아이(`sent_audience`)를 갱신해요.
    아직 정하지 않은 '모르는 얼굴'이 남아 있을 때:
    - 처음 보낼 때 기록(`initial_sent_audience`)이 있으면 처음 받은 집은 그대로 두고 지금 사진에 붙은 아이만 더해요.
      (나중에 전입·신입 아이를 잘못 붙였다가 떼면 처음 받은 집 기록에 없으므로 바로 빠져요.)
    - 기록이 없는 옛 사진은 더 넓게 보이지 않는 쪽으로, 지금 붙은 아이와 기존 `sent_audience`에서 방금 뗀 아이를 빼고 유지해요
      (기존 `sent_audience`조차 없으면 지금 붙은 아이만 남겨 반 전체로 넓히지 않아요).
    모든 얼굴이 정해졌으면 실제로 사진에 붙은 아이만 남겨 빠져야 할 집이 빠지게 해요."""
    if not face_rows:
        return None
    if has_unsettled_faces(face_rows):
        tagged = {f["child_id"] for f in face_rows if f["child_id"]}
        if initial_sent_audience is not None:
            shown = set(initial_sent_audience) | tagged
            return sorted(key for key in shown if key in children and not children[key].get("withdrawn_at"))
        if photo.get("sent_audience") is None:
            return sorted(key for key in tagged if key in children and not children[key].get("withdrawn_at"))
        shown = set(photo["sent_audience"]) | tagged
        if before_child_id is not None and before_child_id != added_child_id and before_child_id not in tagged:
            shown.discard(before_child_id)
        return sorted(key for key in shown if key in children and not children[key].get("withdrawn_at"))
    return decide_audience(photo, face_rows, children)


def audience(photo, face_rows, children, hidden=()):
    """이 사진을 볼 아이(그 집)예요. 보낸 사진은 보낼 때 정한 아이만 읽고, 다시 계산하지 않아요(영민 #767: 이미 보낸 사진이
    넓어지거나, 나중에 들어온 아이 집에 들어오기 전 사진이 보이면 안 돼요). 보내기 전이면 지금 정하는 대로 계산해요.
    어느 쪽이든 숨길 아이(동의 철회 등)와 퇴소한 아이는 지금 기준으로 바로 빼요. None은 아이별로 가르지 않는 사진이에요."""
    shown = photo.get("sent_audience")
    if shown is None:
        shown = decide_audience(photo, face_rows, children)
    if shown is None:
        return None
    return {key for key in shown if key in children and key not in hidden and not children[key].get("withdrawn_at")}


def receivers(photo, face_rows, children, hidden=()):
    """이 사진을 받을 (보호자, 아이) 짝이에요. 가정 목록(can_receive)·사진 알림·알림장 표지가 같은 판정(audience)을 써요."""
    if photo["status"] != "published":
        return set()
    return {(guardian, child) for child in audience(photo, face_rows, children, hidden) or ()
            for guardian in children[child]["guardian_ids"]}


def received_children(user, photo, face_rows, children, hidden=()):
    """이 보호자의 자녀 중 이 사진을 받는 아이 번호만 돌려줘요. 다른 집 아이 번호는 넣지 않아요."""
    return sorted(
        (child for guardian, child in receivers(photo, face_rows, children, hidden) if guardian == user.id),
        key=str,
    )


def can_receive(user, photo, face_rows, children, hidden=()):
    return any(guardian == user.id for guardian, _ in receivers(photo, face_rows, children, hidden))


def eligible(child_id, photo, children, consented):
    return (child_id in children and child_id in consented
            and children[child_id]["classroom_id"] == photo["classroom_id"])


def check_child(child_id, photo, children, consented):
    if child_id is not None and not eligible(child_id, photo, children, consented):
        raise ApiError(422, "VALIDATION_FAILED", field="child_id", problem="얼굴 찾기에 동의한 우리 반 아이만 정할 수 있어요.")
