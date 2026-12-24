"""포토 담당의 저장 및 읽기 창구. 얼굴 특징값과 파일 경로는 검토에 넘기지 않는다."""

from collections import defaultdict
from datetime import date
import json
from math import isfinite
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from agents.photos.quality import BLUR_THRESHOLD
from app.core import class_photos as rules, config, consents, users
from app.core.constants import CONSENT_VERSION
from app.core.errors import ApiError
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Incident, RoleResult, Scope, WorkItem
from app.modules.orchestration.scope import build_scope
from app.modules.photos import review
from app.modules.photos.review import review_photos as review_photos


def lock_org(connection, org_id):
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {"key": f"photos:{org_id}"})


def context(connection, org_id):
    children = {r["id"]: dict(r) for r in connection.execute(text("""
        SELECT c.*, ARRAY(SELECT g.user_id FROM child_guardians g
          WHERE (g.child_id,g.org_id)=(c.id,c.org_id)) AS guardian_ids FROM children c WHERE c.org_id=:org
    """), {"org": org_id}).mappings()}
    agreed = set(connection.scalars(text("""SELECT user_id FROM user_consents
        WHERE org_id=:org AND item='child_face' AND terms_version=:version"""),
        {"org": org_id, "version": CONSENT_VERSION}))
    return children, {c for c, row in children.items() if agreed.intersection(row["guardian_ids"])}


class Permission(NamedTuple):
    ai_allowed: bool
    consent_missing: bool


def _agreed(conn, org_id):
    """현재 약관 판의 얼굴 동의와 AI 처리 확인을 분리한다. 두 항목은 같은 보호자가 확인해야 한다."""
    children, consented = context(conn, org_id)
    agreed = defaultdict(dict)
    for uid, item, at in conn.execute(text("""
        SELECT user_id,item,agreed_at FROM user_consents WHERE org_id=:org AND terms_version=:version
    """), dict(org=org_id, version=CONSENT_VERSION)):
        agreed[uid][item] = at
    staff = {uid for uid, items in agreed.items() if consents.view("teacher", items)["complete"]}
    guardians = {uid for uid, items in agreed.items() if {"ai_processing", "child_info", "child_face"} <= items.keys()}
    ai = {cid for cid, c in children.items()
          if consents.child_view(cid, c["display_name"], c["guardian_ids"], guardians)["complete"]}
    return children, consented, staff, ai


def family(conn, org_id):
    """가정에 보여 줄 때는 아이마다 따로 본다. 같이 찍힌 다른 아이의 동의·퇴소·반 이동으로 숨기지 않는다."""
    children, consented, _, ai = _agreed(conn, org_id)

    def hidden(photo, faces):
        result = rules.hidden_children(faces, children, consented)
        moved = {f["child_id"] for f in faces if f["child_id"] in consented
                 and not rules.eligible(f["child_id"], photo, children, ai)}
        # 기존 가정 공개는 동의 철회와 반 이동을 구별한다.
        if moved and store.started_design(conn, "photo", photo["id"]) == "a":
            result |= moved
        return result

    return children, hidden


def consent(conn, org_id):
    """교사 검토와 외부 AI 전송은 사진 속 모든 아이의 조건을 함께 본다."""
    children, consented, staff, ai = _agreed(conn, org_id)

    def check(photo, faces=None):
        # 탐지 전에는 얼굴을 모르므로 반의 보호자 연결을 기준으로 먼저 검사한다.
        if faces is None:
            tagged = {cid for cid, c in children.items()
                      if c["classroom_id"] == photo["classroom_id"] and c["guardian_ids"]}
        else:
            tagged = {f["child_id"] for f in faces if f["child_id"]}
        missing = faces is not None and (any(rules.erased(f) for f in faces) or not tagged <= consented or any(
            not rules.eligible(cid, photo, children, ai) for cid in tagged))
        allowed = photo["uploaded_by"] in staff and tagged <= ai
        return Permission(allowed, missing)

    return children, consented, check


def processing(conn, org_id, photo_id):
    lock_org(conn, org_id)
    return conn.execute(text("""
        SELECT * FROM class_photos WHERE org_id=:org AND id=:id AND status='processing' FOR UPDATE
    """), dict(org=org_id, id=photo_id)).mappings().one_or_none()


def save_analysis(conn: Connection, org_id: UUID, photo_id: UUID, score: float, faces: list[dict]) -> None:
    photo = processing(conn, org_id, photo_id)
    if not photo:
        return
    children, consented, check = consent(conn, org_id)
    if not check(photo).ai_allowed:
        raise ApiError(403, "CONSENT_REQUIRED")
    _save(conn, photo, children, consented, score, faces)


def _save(conn, photo, children, consented, score, faces):
    org_id, photo_id = photo["org_id"], photo["id"]
    if not isfinite(score) or score < 0:
        raise ValueError("사진 품질 점수를 확인해 주세요.")
    for face in faces:
        if (face["org_id"], face["photo_id"]) != (org_id, photo_id):
            raise PermissionError("다른 원 또는 사진의 얼굴이에요.")
        rules.check_child(face["child_id"], photo, children, consented)
        for candidate in face["candidates"]:
            rules.check_child(UUID(str(candidate["child_id"])), photo, children, consented)
        if (face["decision"] == "auto") != (face["child_id"] is not None):
            raise ValueError("얼굴 판정과 아이가 일치하지 않아요.")
    for face in faces:
        conn.execute(text("""INSERT INTO class_photo_faces
            (id,org_id,photo_id,box,det,embedding,decision,candidates,child_id)
            VALUES (:id,:org_id,:photo_id,CAST(:box AS jsonb),:det,:embedding,:decision,CAST(:candidates AS jsonb),:child_id)
        """), rules.kept(dict(face, box=json.dumps(face["box"]), candidates=json.dumps(face["candidates"]))))
    conn.execute(text("UPDATE class_photos SET blur_score=:score,status=:status WHERE id=:id AND org_id=:org"),
                 dict(score=score, status="blurry" if score < BLUR_THRESHOLD else "ready", id=photo_id, org=org_id))
    review.finish(conn, photo, photo["uploaded_by"])


def _check_scope(conn, org_id, scope):
    actor = users.get_user(scope.actor_id, conn)
    if scope.org_id != org_id or scope.guardian_id or not actor or actor.role not in ("teacher", "director"):
        raise PermissionError("같은 원 교직원 전용")
    build_scope(conn, org_id, actor, classroom_id=scope.classroom_id, child_id=scope.child_id)


def _results(conn, org_id, scope, *, day=None, ids=None):
    _check_scope(conn, org_id, scope)
    # 선택한 원본의 교사 검토에만 얼굴 후보를 포함한다. 알림장은 확정된 태그만 쓴다.
    candidate = json.dumps([{"child_id": str(scope.child_id)}]) if ids is not None and scope.child_id else None
    photos = conn.execute(text("""
        SELECT id,classroom_id,taken_on,uploaded_by,status,created_at,blur_score,
               CAST(:candidate AS jsonb) IS NOT NULL AND EXISTS (
                   SELECT FROM class_photo_faces f WHERE f.org_id=:org AND f.photo_id=p.id
                     AND f.decision='ambiguous' AND f.candidates @> CAST(:candidate AS jsonb)
               ) AS candidate_match
        FROM class_photos p
        WHERE org_id=:org AND classroom_id=:room AND status<>'removed'
          AND (CAST(:day AS date) IS NULL OR taken_on=:day)
          AND (CAST(:ids AS uuid[]) IS NULL OR id=ANY(CAST(:ids AS uuid[]))) ORDER BY created_at,id
    """), dict(org=org_id, room=scope.classroom_id, day=day, candidate=candidate,
              ids=list(ids) if ids is not None else None)).mappings().all()
    if not photos:
        return []
    grouped = face_metadata(conn, org_id, [p["id"] for p in photos])
    _, consented, check = consent(conn, org_id)
    result = []
    for p in photos:
        faces = grouped[p["id"]]
        tagged = [f for f in faces if f["child_id"] == scope.child_id and f["decision"] == "auto"]
        if scope.child_id and not tagged and not (p["candidate_match"] and scope.child_id in consented):
            continue
        allowed, missing = check(p, faces)
        ambiguous = sum(f["decision"] == "ambiguous" for f in faces)
        blurry = p["status"] == "blurry" or (p["blur_score"] is not None and p["blur_score"] < BLUR_THRESHOLD)
        result.append(dict(id=p["id"], taken_on=p["taken_on"], status=p["status"], created_at=p["created_at"], blurry=blurry,
                           consent_missing=missing, ai_allowed=allowed, ambiguous_face_count=ambiguous,
                           confirmed=bool(tagged and tagged[0]["decided_by"]), face_count=len(faces),
                           unknown_face_count=sum(f["decision"] == "unknown" for f in faces),
                           publishable=p["status"] in ("ready", "published") and not blurry and not missing
                           and bool(faces) and all(f["decision"] == "auto" and f["child_id"] for f in faces)))
    return result


def face_metadata(conn, org_id, ids):
    grouped = defaultdict(list)
    for face in conn.execute(text("""
        SELECT photo_id,decision,child_id,decided_by,decided_at,octet_length(embedding) AS embedding
        FROM class_photo_faces WHERE org_id=:org AND photo_id=ANY(:ids) ORDER BY id
    """), dict(org=org_id, ids=ids)).mappings():
        grouped[face["photo_id"]].append(face)
    return grouped


def cover_photos(conn, org_id, photo_ids, *, lock=False, processing=True):
    """알림장 입력에 연결된 표지 후보. 호출자는 validate_covers 또는 note_photos로 반·날짜를 대조한다.
    처리 중 사진과 정리에 실패한 사진은 동의를 아직 못 봐서 processing=False(A)면 뺀다. legacy는 예전처럼 넣는다.
    hidden은 이 사진을 보여 주지 않을 아이다. note_photos가 받는 아이마다 뺀다."""
    if not photo_ids:
        return []
    sql = """SELECT id,org_id,classroom_id,taken_on,status,uploaded_by,sent_audience FROM class_photos
             WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[])) AND status<>'removed'
             ORDER BY id"""
    photos = conn.execute(text(sql + (" FOR SHARE" if lock else "")),
                          dict(org=org_id, ids=list(photo_ids))).mappings().all()
    faces = face_metadata(conn, org_id, [p["id"] for p in photos])
    children, hidden = family(conn, org_id)
    return [{**{k: p[k] for k in ("id", "org_id", "classroom_id", "taken_on", "status")}, "hidden": hidden(p, faces[p["id"]]),
             "audience": rules.audience(p, faces[p["id"]], children, hidden(p, faces[p["id"]]))}
            for p in photos if processing or p["status"] not in ("processing", "failed")]


def photo_results(conn: Connection, org_id: UUID, scope: Scope, photo_ids: tuple[UUID, ...]) -> list[dict]:
    if not isinstance(photo_ids, (list, tuple)) or not all(isinstance(pid, UUID) for pid in photo_ids):
        raise ValueError("서버가 지정한 사진 ID가 필요해요.")
    return _results(conn, org_id, scope, ids=photo_ids)


def activity_photos(conn, user, scope, photo_ids, record=None):
    """활동 제안에 쓸 수 있는 사진을 교사가 고른 순서대로 읽는다."""
    from app.modules.photos.class_photos import checked

    rows = photo_results(conn, user.org_id, scope, tuple(photo_ids))
    by_id = {r["id"]: checked(conn, user, r["id"]) for r in rows}
    if record:
        record(rows)
    return [by_id[key] for key in photo_ids if key in by_id]


def child_photos(conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[dict]:
    if not scope.child_id:
        raise PermissionError("아이를 지정해 주세요.")
    return [dict(id=p["id"], status=p["status"], confirmed=p["confirmed"])
            for p in _results(conn, org_id, scope, day=day)
            if p["status"] not in ("processing", "failed") and not p["consent_missing"] and p["ai_allowed"]]


def day_status(conn: Connection, org_id: UUID, scope: Scope, day: date) -> dict:
    rows = _results(conn, org_id, scope, day=day)
    processing = [p["created_at"] for p in rows if p["status"] == "processing"]
    if config.settings.agent_design == "legacy":
        ready = [photo["id"] for photo in rows if photo["status"] == "ready"]
        blurry = sum(p["status"] == "blurry" for p in rows)
    else:
        ready = [p["id"] for p in rows if p["status"] == "ready" and p["ai_allowed"] and not p["consent_missing"]]
        blurry = sum(p["blurry"] for p in rows)
    return dict(photo_count=len(rows), ready_count=len(ready), ready_photo_ids=ready,
                processing_count=len(processing), oldest_processing=min(processing, default=None),
                blurry_count=blurry, publishable_count=sum(p["publishable"] for p in rows),
                unknown_face_count=sum(p["unknown_face_count"] for p in rows),
                ambiguous_face_count=sum(p["ambiguous_face_count"] for p in rows))


def photo_status(conn: Connection, org_id: UUID, scope: Scope, day: date) -> dict:
    # 모델 도구에는 집계만 준다. 개별 ID와 대기 시작 시각은 마감 실행기에서만 쓴다.
    status = day_status(conn, org_id, scope, day)
    return {key: value for key, value in status.items() if key.endswith("_count")}


class PhotoTools:
    """감독 한 번에 한 인스턴스. 같은 항목의 두 도구가 같은 사진 묶음과 동의 판정을 쓴다."""

    photo_status = staticmethod(photo_status)
    child_photos = staticmethod(child_photos)
    save_analysis = staticmethod(save_analysis)

    def __init__(self):
        # shortcut: 04가 review_photos에 조회 결과를 직접 넘길 때 이 임시 보관을 없앤다.
        self.pending = None

    def photo_results(self, conn: Connection, org_id: UUID, scope: Scope, photo_ids: tuple[UUID, ...]) -> list[dict]:
        rows = photo_results(conn, org_id, scope, photo_ids)
        self.pending = (conn, org_id, scope, rows)
        return rows

    def review_photos(self, conn: Connection, org_id: UUID, incident: Incident, item: WorkItem) -> RoleResult:
        pending, self.pending = self.pending, None
        if pending is None:
            return review_photos(conn, org_id, incident, item)
        if pending[:3] != (conn, org_id, incident.scope):
            raise PermissionError("조회한 사진의 범위가 달라요.")
        _check_scope(conn, org_id, incident.scope)
        return review.draft(org_id, incident, item, pending[3])
