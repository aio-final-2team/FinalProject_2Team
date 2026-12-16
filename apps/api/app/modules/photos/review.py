"""사진별 점검 결과를 한 장으로 묶는다. 검토·보류·사람 보고 저장은 감독이 맡는다."""

from contextlib import nullcontext
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy.engine import Connection

from agents.compare.holds import photo_consent
from agents.graphs.dispatch import dispatch
from agents.graphs.role_tools import stopped
from app.core.request_id import active_trace_id
from app.core.schedule import KST
from app.core.users import get_user
from app.modules.cards import reviews
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, Incident, RoleResult, WorkItem, final_check
from app.modules.orchestration.scope import build_scope


def _line(number, photo):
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
    actor = get_user(actor_id)
    if not actor or actor.role not in ("teacher", "director"):
        raise PermissionError("교직원 전용")
    scope = build_scope(conn, org, actor, classroom_id=photo["classroom_id"], child_id=photo.get("child_id"))
    incident = Incident(org, pid, "photo", pid, version, None, scope, active_trace_id.get() or str(pid))
    return incident, store.enqueue(conn, org, incident)


def finish(conn, photo, actor_id, version=1):
    if store.started_design(conn, "photo", photo["id"]) != "a":
        return
    from app.modules.photos import ports

    incident, key = enqueue(conn, photo, actor_id, version)
    until = datetime.now(KST) + timedelta(minutes=5)
    claim = store.claim(conn, incident.org_id, key, until)
    if claim:
        # 아이별 검토는 서버가 선택한 원본을 한 사건으로 전달한다.
        owners = SimpleNamespace(transaction=lambda: nullcontext(conn), store=store, cards=reviews,
                                 photos=ports.PhotoTools(), final_check=final_check)
        dispatch(incident, owners, claim, lease_until=until, parallel=False,
                 inputs={"photo_ids": photo.get("photo_ids", (incident.source_id,))})
