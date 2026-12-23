"""보호자가 올린 얼굴은 원본 없이 다섯 평균만 남겨요. mock·DB 공통 규칙이에요."""
from collections import Counter
from datetime import datetime, timezone
from io import BytesIO
import logging
from math import atan2, degrees, floor, hypot
from threading import Lock

import numpy as np
from PIL import Image
from pydantic import BaseModel, ConfigDict, FiniteFloat, ValidationError

from agents.photos import faces
from agents.photos.decide import AUTO_COSINE
from app.core.errors import ApiError

COUNT, MAX_BYTES, PROCESS_SECONDS = 30, 300 * 1024, 300
OUTLIER_COSINE = .3
DIRECTION_COSINE = .99
# 저장해 둔 실패 이유 → 보호자 응답의 reason. 담임용 응답(classroom)에는 싣지 않아요.
FAILURE = {"insufficient": "few", "directions": "directions", "mismatch": "mismatch"}
# 비는 방향 이름은 이 다섯 가지뿐이에요(오른쪽·위·왼쪽·아래는 화면 게이지의 네 방향 묶음, front는 정면).
GROUP_NAME = {-1: "front", 0: "right", 1: "up", 2: "left", 3: "down"}
DIRECTIONS = tuple(GROUP_NAME.values())
SLOTS = Counter(["center"] * 6 + [f"{i}-{size}" for i in range(12) for size in ("small", "large")])
_INFER_LOCK = Lock()
log = logging.getLogger(__name__)


class Slot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    slot: str
    yaw: FiniteFloat
    pitch: FiniteFloat


def validate(slots, images):
    try:
        slots = [Slot.model_validate(s).model_dump() for s in slots]
        if Counter(s["slot"] for s in slots) != SLOTS or len(images) != COUNT:
            raise ValueError()
        centers = 0
        for slot in slots:
            x, y = slot["yaw"], slot["pitch"]
            magnitude = hypot(x, y)
            if slot["slot"] == "center":
                # 첫 정면은 기준점을 만든 프레임일 수 있어요. 이후 정면만 상대 반경을 검사해요.
                valid = abs(x) < .12 if centers == 0 else magnitude < .072
                centers += 1
            else:
                angle = (degrees(atan2(-y, x)) + 360) % 360
                bin_id = floor(angle / 30 + .5) % 12
                size = "small" if magnitude < .25 else "large"
                valid = .12 <= magnitude <= .7 and slot["slot"] == f"{bin_id}-{size}"
            if not valid:
                raise ValueError()
        for data in images:
            if not 0 < len(data) <= MAX_BYTES:
                raise ValueError()
            with Image.open(BytesIO(data)) as image:
                if image.format != "JPEG" or image.size != (480, 480):
                    raise ValueError()
                image.load()
    except (ValidationError, TypeError, ValueError, OSError, Image.DecompressionBombError):
        raise ApiError(422, "VALIDATION_FAILED", field="files") from None
    return slots


def unit(value):
    vector = np.asarray(value, dtype=float)
    length = np.linalg.norm(vector)
    return vector / length if vector.shape == (512,) and np.isfinite(vector).all() and length > 0 else None


def extract(slots, images, active=None, gaps=None):
    """gaps를 주면 비는 방향 이름을 거기에 담아 줘요(사진·특징값·점수는 담지 않아요)."""
    rows = []
    with _INFER_LOCK:
        for slot, data in zip(slots, images):
            if active is not None and not active():
                return 0, [], "cancelled"
            found = faces.detect(data)
            emb = unit(found[0].emb) if len(found) == 1 else None
            if emb is not None:
                rows.append((slot["slot"], emb))
    centers = [v for s, v in rows if s == "center"]
    center = unit(np.mean(centers, axis=0)) if centers else None
    good = [(s, v) for s, v in rows if center is not None and float(v @ center) >= OUTLIER_COSINE]
    front = any(s == "center" for s, _ in good)
    if rows and not front and gaps is not None:
        gaps.append("front")  # 얼굴은 잡혔는데 정면이 하나도 없어요
    if len(good) < 20 or not front:
        return len(good), [], "insufficient"
    groups = {}
    for slot, emb in good:
        group = -1 if slot == "center" else ((int(slot.split("-")[0]) + 1) % 12) // 3
        groups.setdefault(group, []).append(emb)
    if len(groups) != 5:
        if gaps is not None:
            gaps.extend(name for group, name in GROUP_NAME.items() if group not in groups)
        return len(good), [], "directions"
    means = [unit(np.mean(groups[g], axis=0)) for g in sorted(groups)]
    if any(float(a @ b) >= DIRECTION_COSINE for i, a in enumerate(means) for b in means[i + 1:]):
        return len(good), [], "directions"
    return len(good), means, None


def view(event):
    if event is None or event["detail"]["status"] == "none":
        return dict(status="none", used=0, total=0, updated_at=None)
    detail = event["detail"]
    status = detail["status"]
    if status == "processing" and (datetime.now(timezone.utc) - event["created_at"]).total_seconds() > PROCESS_SECONDS:
        status = "failed"
    out = dict(status=status, used=detail["used"], total=detail["total"], updated_at=event["created_at"])
    if status == "failed":
        # 보호자가 바로 할 행동이 갈리도록 이유를 알려요. 모르는 이유와 시간 초과는 서버 오류로 읽어요.
        out["reason"] = FAILURE.get(detail.get("reason"), "error")
        if missing := [m for m in detail.get("missing") or [] if m in DIRECTIONS]:
            out["missing"] = missing
    return out


def classroom(user, classroom_id):
    """담임에게는 상태와 시각만 줘요. 장수와 실패 이유는 보호자 화면과 처리 이력에만 있어요."""
    from app import backend
    try:
        rows = backend.face_enrollment.classroom(user, classroom_id)
    except ApiError:
        raise ApiError(403, "FORBIDDEN_ROLE") from None  # 다른 반은 없는 반과 똑같이 막아요.
    views = [(child_id, name, view(event)) for child_id, name, event in rows]
    return {"items": [dict(child_id=child_id, display_name=name, status=v["status"], updated_at=v["updated_at"])
                      for child_id, name, v in views]}


def operate(user, child_id, action="get"):
    from app import backend
    with backend.face_enrollment.storage(user, child_id) as repo:
        current = repo.latest()
        if action == "get":
            return view(current)
        if action == "delete":
            repo.replace([])
            repo.save("none", 0)
            return
        if view(current)["status"] == "processing":
            raise ApiError(409, "INVALID_TRANSITION")
        return repo.save("processing", 0), repo.consent


def run(user, child_id, token, consent, slots, images):
    from app import backend

    def active():
        try:
            with backend.face_enrollment.storage(user, child_id) as repo:
                current = repo.latest()
                return (repo.consent == consent and current is not None and current["id"] == token
                        and view(current)["status"] == "processing")
        except ApiError:
            return False

    gaps = []
    try:
        if not active():
            return
        used, embeddings, reason = extract(slots, images, active, gaps)
        if reason == "insufficient" and gaps:
            reason = "directions"  # 장수가 모자란 게 아니라 정면이 빈 거예요
    except Exception as error:
        log.warning("face_enrollment_failed error_type=%s", type(error).__name__)
        used, embeddings, reason, gaps = 0, [], "detector_error", []
    try:
        with backend.face_enrollment.storage(user, child_id) as repo:
            current = repo.latest()
            if repo.consent != consent or current is None or current["id"] != token or view(current)["status"] != "processing":
                return
            existing = [unit(v) for v in repo.gallery()]
            if not reason and existing and not any(float(a @ b) >= AUTO_COSINE for a in existing if a is not None for b in embeddings):
                reason = "mismatch"
            if not reason:
                repo.replace(embeddings)
            repo.save("failed" if reason else "ready", used, reason, gaps or None)
    except ApiError:
        return
    except Exception as error:
        log.warning("face_enrollment_save_failed error_type=%s", type(error).__name__)
