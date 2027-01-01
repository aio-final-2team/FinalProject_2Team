"""알림장 담당의 돌봄 검토. 보호자 글의 인용만 옮기고 처리는 돌봄 화면에 맡긴다."""

import os
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from agents.ask import Door
from agents.guardrails.injection import hide_suspicious
from app.core import users
from app.core.care import care_view
from app.core.constants import CARE_REQUEST_TYPES
from app.core.db import transaction
from app.core.schedule import KST
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Incident, RoleResult, WorkItem
from app.modules.orchestration.scope import build_scope
from app.modules.requests import care, care_read, commands, ports


class SupersededCare(RoleResult):
    """정상적으로 폐기한 판이다. role_worker가 미완료로 분류하는 빈 RoleResult와 구별한다."""


def close_inputs(payload):
    """마감·재생성에서 holds.empty_close에 전달할 활동·관찰·돌봄 여부만 계산한다."""
    children = payload["children"]
    activities = bool((payload.get("activities") or "").strip()) or any(
        item["confirmed"] and item["text"].strip() for item in payload.get("activity_items", ()))
    records = any((child.get("memo") or "").strip() for child in children)
    active = any(not (req["care"]["cancelled_by_parent"] or req["care"]["rejection"])
                 for child in children for req in child["requests"] if req["type"] in CARE_REQUEST_TYPES)
    return activities, records, active


def care_changed(conn: Connection, org_id: UUID, request_id: UUID, change: str) -> None:
    from app.modules.daily_notes import notes

    req = ports.get_request(conn, org_id, request_id, lock=True)
    if req["type"] not in CARE_REQUEST_TYPES:
        raise ValueError("돌봄 요청이 아니에요")
    notes.care_changed(conn, req, change)


def _snapshot(conn, incident, item, *, lock=False):
    org, rid, scope = incident.org_id, incident.source_id, incident.scope
    req = ports.get_request(conn, org, rid, lock=lock)
    if (req["type"], req["classroom_id"], req["child_id"], req["requester_id"]) != (
            item.work_type, scope.classroom_id, scope.child_id, scope.guardian_id):
        raise PermissionError("배정과 돌봄 요청의 대상이 달라요")
    if req["status"] not in ("received", "assigned"):
        return None
    parent = users.get_user(scope.guardian_id, conn)
    if not parent or parent.role != "parent":
        raise PermissionError("보호자 계정을 확인할 수 없어요")
    build_scope(conn, org, parent, classroom_id=scope.classroom_id, child_id=scope.child_id)
    messages = ports.care_messages(conn, org, rid)
    if not messages or messages[-1]["id"] != incident.input_version or messages[-1]["sender_role"] != "parent":
        return None
    history = care.history(conn, req)
    current = care_view(history, req["type"], req["care_detail"])
    if current["completed_at"] or current["cancelled_by_parent"] or current["rejection"]:
        return None
    # 보호자가 칸을 고친 뒤에는 앞 글의 약이나 인계자를 다시 넣지 않는다(약을 바꿨는데 앞 약의 양이 붙는다). 할 날은 다른 칸과 섞이지 않으니 글에서 읽는다.
    latest = next((e for e in reversed(history) if e["action"] == "care_updated" or e["detail"].get("care_message")), None)
    edited = bool(latest) and latest["action"] == "care_updated"
    first = sum(m["sender_role"] == "parent" for m in messages) == 1
    return current["version"], req["status"], req["care_detail"], messages[-1]["body"], messages[-1]["created_at"], first, edited


def _proposal(kind, snapshot, target):
    _, status, detail, body, sent, first, edited = snapshot
    # 추가 글은 새 판이다. 지난 글의 읽음 표시만 제외하고 사람이 입력한 값은 그대로 둔다.
    fields = care_read.empty_fields(kind, {k: v for k, v in detail.items() if k != care_read.READ_MARK})
    if not first and care_read.DATE_FIELD not in fields:
        fields.append(care_read.DATE_FIELD)  # 화면에서 고른 날도 새 글에서 바꾸겠다고 할 수 있어요
    split = "med_index" in detail  # 보호자가 카드에서 약마다 나눠 보냈다. 같은 글에서 다시 읽으면 다른 약의 값이 붙는다
    if edited or split:
        fields = [key for key in fields if key == care_read.DATE_FIELD]
    elif not first and "pickup_name" in fields and "pickup_relation" not in fields:
        # "할머니가 가요" 뒤에 "이모 김영희가 가요"면 이름만 채워 "김영희·할머니"가 되지 않게 이름과 관계를 한 사람으로 같이 읽는다.
        fields.append("pickup_relation")
    if status not in ("received", "assigned") or not body or edited and not fields or not os.getenv("LLM_MODEL_SUPERVISOR"):
        return {}
    with transaction() as conn:
        family, about = care_read.reading_about(conn, target)
    # 등록된 보호자를 눌러 보내면 빈 칸이 없다. 그래도 형제가 있으면 "둘 다 데리러 가요"인지 글을 읽어야 그 아이 칸도 생긴다.
    # 여러 날 부탁의 둘째 날부터는 첫날이 같은 글을 읽고 형제 칸을 날마다 만들어 두니 다시 읽지 않는다.
    # 투약은 칸이 다 차 있어도 읽는다. 카드가 둘 중 한 약만 채워 보냈으면 담임이 약이 하나인 줄 안다.
    alone = len(family) < 2
    if not fields and (detail.get("copied_from") or first and detail.get("days_from")
                       or alone and (kind != "medication" or split and first)):
        return {}
    if edited:  # 형제 칸까지 새로 만들지 않고 할 날만 읽는다
        family = []
    sent = sent.astimezone(KST).date()
    # 지시로 보이는 문장만 가리고 나머지 칸은 읽는다. 글자 위치가 그대로라 인용 대조도 같다.
    values = care_read.propose(kind, hide_suspicious(body), fields, Door("투약·귀가 읽기", about), sent=sent,
                               children=family, events=care_read.requester_days(target, fields, sent), filled=detail)
    if split and first:
        values.pop(care_read.MANY, None)
    return values if fields or not alone or values.get(care_read.MANY) else {}


def _claimed(conn, org_id, incident, item):
    """이 실행이 맡은 최신 배정일 때만 참이다. 권한이 맞지 않으면 오류로 막는다."""
    kind, rid = item.work_type, incident.source_id
    if (org_id != incident.org_id or incident.source_kind != "request" or kind not in CARE_REQUEST_TYPES
            or incident.request_type != kind or incident.scope.guardian_id != incident.scope.actor_id
            or store.started_design(conn, "request", rid) != "a"):
        raise PermissionError("보호자의 A 돌봄 접수만 검토할 수 있어요")
    claim = item.claim
    if claim is None:
        raise ValueError("실행자의 돌봄 선점이 필요해요")
    items = store.list_items(conn, org_id, incident.incident_id, incident.input_version)
    work = next((r for r in items if (r["id"], r["seq"], r["work_type"]) == (
        claim.dispatch_id, item.seq, kind)), None)
    if not work or work["attempt"] != claim.attempt or not work["lease_until"]:
        return False
    return (work["source_kind"], work["source_id"], work["classroom_id"], work["child_id"],
            work["evidence_start"], work["evidence_end"]) == (
            "request", str(rid), incident.scope.classroom_id, incident.scope.child_id, *(item.evidence_span or (None, None)))


def prepare_care(org_id: UUID, incident: Incident, item: WorkItem):
    """요청을 읽고 DB 연결을 돌려준 뒤 AI로 빈 칸을 읽는다. 지난 판이면 None이다."""
    with transaction() as conn:
        snapshot = _snapshot(conn, incident, item) if _claimed(conn, org_id, incident, item) else None
    if not snapshot:
        return None
    return snapshot, _proposal(item.work_type, snapshot, dict(org_id=org_id, child_id=incident.scope.child_id,
                                                              requester_id=incident.scope.guardian_id))


def review_care(conn: Connection, org_id: UUID, incident: Incident, item: WorkItem, prepared) -> RoleResult:
    """prepare_care로 읽어 둔 값을 적용한다. 그 사이 메시지, 돌봄 판, 대상이나 선점이 바뀌었으면 버린다."""
    kind, rid, claim = item.work_type, incident.source_id, item.claim
    if not _claimed(conn, org_id, incident, item) or not prepared:
        return SupersededCare(item)
    snapshot, values = prepared
    now = _snapshot(conn, incident, item, lock=True)
    def comparable(state):
        return None if state is None else (state[0], state[1], care_read._without_pickup_check(state[2]), *state[3:])
    if comparable(snapshot) != comparable(now):
        # 읽는 사이 보호자가 다른 칸만 고쳤으면 읽은 날은 살린다. 새 글·취소·보호자가 직접 고른 날이면 버린다.
        values = care_read.only_date(values, now[2]) if now and now[-1] and now[3:5] == snapshot[3:5] else {}
        if not values:
            return SupersededCare(item)
        snapshot = now
    claimed = store.get_dispatch(conn, org_id, claim.dispatch_id, lock=True)
    if (claimed["status"] != "open" or claimed["attempt"] != claim.attempt or not claimed["lease_until"]
            or claimed["lease_until"] <= conn.scalar(text("SELECT clock_timestamp()"))):
        return SupersededCare(item)
    if values:
        version, *_ = snapshot
        req = ports.get_request(conn, org_id, rid, lock=True)
        detail, moved = care_read.apply_read(conn, dict(req), values)
        commands.update_care(conn, org_id, rid, version, {"care_detail": detail})
        # 할 날이 바뀌면 그날 알림장에 줄을 새로 넣고 다른 날 알림장에서는 빼요
        care_changed(conn, org_id, rid, "received" if moved else "care_updated")
    label = "투약" if kind == "medication" else "귀가"
    # shortcut: 감독의 검토 저장은 별도 트랜잭션이다. 종료 여부는 저장할 때, 새 글 여부는 20 연결 때 재검사한다.
    return RoleResult(item, needs_info=(f"{label} 요청을 돌봄 화면에서 확인해 주세요.",))
