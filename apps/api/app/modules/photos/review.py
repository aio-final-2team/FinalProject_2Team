"""사진별 점검 결과를 한 장으로 묶는다. 검토·보류·사람 보고 저장은 감독이 맡는다."""

from datetime import datetime
import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from agents.compare.holds import photo_consent
from agents.graphs.role_tools import stopped
from app.core.request_id import active_trace_id
from app.core.schedule import KST
from app.core.users import get_user
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, Incident, RoleResult, WorkItem
from app.modules.orchestration.scope import build_scope


def _line(number, photo):
    if photo["status"] == "failed":
        return f"사진 {number} — 정리하지 못했어요. 다시 올려 주세요"
    if photo["status"] == "processing":
        return f"사진 {number} — 처리 중"
    reasons = []
    if photo["blurry"]:
        reasons.append("흐림")
    if photo["ambiguous_face_count"]:
        reasons.append("얼굴 인식 불확실, 선생님이 확인해 주세요")
    if not photo["face_count"]:
        reasons.append("얼굴 감지 안 됨")
    elif photo["unknown_face_count"]:
        reasons.append("확인되지 않은 얼굴")
    if not photo["ai_allowed"]:
        reasons.append("AI 처리 동의 확인 필요")
    published = photo["status"] == "published"
    if published:
        reasons.append("게시 중")
    if photo["consent_missing"]:
        reasons.append("공개 동의 없음")
        reasons.append("즉시 공개 중단을 검토해 주세요" if published else "동의 확인까지 공개 보류")
    elif photo["publishable"]:
        reasons.append("얼굴·공개 동의 확인됨" if published else "얼굴·공개 동의 확인됨, 공개 가능 후보")
    else:
        reasons.append("공개 유지 여부를 확인해 주세요" if published else "공개 전 교사 확인 필요")
    return f"사진 {number} — " + ", ".join(reasons)


def review_photos(conn: Connection, org_id: UUID, incident: Incident, item: WorkItem) -> RoleResult:
    from app.modules.photos.ports import photo_results

    rows = photo_results(conn, org_id, incident.scope, (incident.source_id,))
    return draft(org_id, incident, item, rows)


def draft(org_id, incident, item, rows):
    if item.work_type != "photo" or incident.org_id != org_id:
        raise PermissionError("포토 배정을 확인해 주세요.")
    lines = [_line(i, p) for i, p in enumerate(rows, 1)]
    card = CardDraft("needs_info", "photo", {
        "text": "\n".join(lines) or "검토할 사진이 없어요. 등록 내역을 확인해 주세요.",
        "evidence_ids": [str(p["id"]) for p in rows],
    }, incident.scope.child_id)
    return stopped(RoleResult(item, (card,)), photo_consent(rows))


def enqueue(conn, photo, actor_id, version=1):
    """서버가 검토 대상으로 지정한 아이만 배정에 넣는다. 얼굴 판정으로 대상을 추측하지 않는다."""
    org, pid = photo["org_id"], photo["id"]
    actor = get_user(actor_id, conn)
    if not actor or actor.role not in ("teacher", "director"):
        raise PermissionError("교직원 전용")
    scope = build_scope(conn, org, actor, classroom_id=photo["classroom_id"], child_id=photo.get("child_id"))
    incident = Incident(org, pid, "photo", pid, version, None, scope, active_trace_id.get() or str(pid))
    return incident, store.enqueue(conn, org, incident)


def _upload_batch(conn, photo):
    # 명시한 원본은 서버가 선택한 범위다. 그 밖에는 업로드 이력의 목록만 묶는다.
    if "photo_ids" in photo or photo.get("child_id"):
        return photo, ()
    ids = conn.scalar(text("""
        SELECT detail->'photo_ids' FROM events WHERE org_id=:org AND action='class_photo_uploaded'
          AND detail->'photo_ids' @> CAST(:photo AS jsonb) ORDER BY id LIMIT 1
    """), dict(org=photo["org_id"], photo=json.dumps([str(photo["id"])])))
    if not ids or len(ids) == 1:
        return photo, ()
    ids = tuple(map(UUID, ids))
    rows = conn.execute(text("""
        SELECT * FROM class_photos WHERE org_id=:org AND classroom_id=:room AND id=ANY(CAST(:ids AS uuid[]))
        ORDER BY array_position(CAST(:ids AS uuid[]),id)
    """), dict(org=photo["org_id"], room=photo["classroom_id"], ids=list(ids))).mappings().all()
    if len(rows) != len(ids):
        raise LookupError("업로드 묶음의 사진을 확인할 수 없어요.")
    # 분석 저장은 원 잠금 안에서 실행된다. 마지막 원본이 끝나면 대표 사건을 한 번만 선점한다.
    if any(p["status"] == "processing" for p in rows):
        return None, ()
    return dict(rows[0], photo_ids=ids), rows[1:]


def batch_ready(conn, photo):
    """같이 올린 다른 사진이 있고 모두 정리가 끝났는지 본다."""
    return bool(_upload_batch(conn, photo)[1])


def finish(conn, photo, actor_id, version=1):
    if store.started_design(conn, "photo", photo["id"]) != "a":
        return
    from app.modules.orchestration import entry

    photo, members = _upload_batch(conn, photo)
    if photo is None:
        return
    incident, key = enqueue(conn, photo, actor_id, version)
    until = datetime.now(KST) + entry.INTERVAL
    # 원본별 시작 경로 표시는 유지하되 별도 포토 항목은 만들지 않는다.
    for member in members:
        if store.started_design(conn, "photo", member["id"]) == "a":
            _, marker = enqueue(conn, member, actor_id)
            if current := store.claim(conn, incident.org_id, marker, until):
                store.register_items(conn, incident.org_id, current, ())
    claim = store.claim(conn, incident.org_id, key, until)
    if claim:
        # 아이별 검토는 서버가 선택한 원본을 한 사건으로 전달한다.
        entry.run_claimed_review(conn, incident, claim, lease_until=until,
                                 inputs={"photo_ids": photo.get("photo_ids", (incident.source_id,))})
