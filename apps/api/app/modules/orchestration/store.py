"""A 배정 저장소. 호출자가 접수 → 배정 → 카드 → 시간 자원 순으로, 같은 종류는 ID 순으로 잠근다."""

import json
from typing import Literal
from uuid import UUID, uuid5

from sqlalchemy import text
from sqlalchemy.engine import Connection

from agents.graphs.work_types import ROUTES
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from app.core.request_id import active_trace_id
from app.modules.cards import audit as review_audit
from app.modules.orchestration import flow_audit
from app.modules.orchestration.flow_audit import summarize as summarize
from app.modules.orchestration.interfaces import Claim, Hold, Incident, RoleResult, WorkItem
from app.modules.orchestration.recovery import claim as claim, recover_expired as recover_expired
from app.modules.requests import events


def started_design(conn: Connection, source_kind: str, source_id: UUID | int) -> Literal["a", "legacy"]:
    exists = conn.scalar(text("""
        SELECT EXISTS (SELECT FROM agent_dispatch WHERE source_kind=:kind AND source_id=:source)
    """), dict(kind=source_kind, source=str(source_id)))
    return "a" if exists else "legacy"


def get_dispatch(conn: Connection, org_id: UUID, dispatch_id: UUID, *, lock: bool = False) -> dict:
    sql = "SELECT * FROM agent_dispatch WHERE org_id=:org AND id=:id"
    row = conn.execute(text(sql + (" FOR UPDATE" if lock else "")),
                       dict(org=org_id, id=dispatch_id)).mappings().one_or_none()
    if not row:
        raise LookupError("배정을 찾을 수 없어요")
    return dict(row)


def enqueue(conn: Connection, org_id: UUID, incident: Incident) -> UUID:
    """분류 행 ID를 반환한다. 재전달된 사건의 실제 incident_id는 이 행에서 읽는다."""
    if org_id != incident.org_id:
        raise PermissionError("사건의 원이 달라요")
    scope = incident.scope
    params = dict(org=org_id, incident=incident.incident_id, version=incident.input_version,
                  kind=incident.source_kind, source=str(incident.source_id), trace=incident.trace_id,
                  room=scope.classroom_id, child=scope.child_id, teacher=scope.teacher_id)
    # 0036의 유일키는 사건 기준이다. 같은 문서라도 반마다 별개인 입력을 먼저 직렬화한다.
    key = "dispatch:{org}:{room}:{kind}:{source}:{version}".format(**params)
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {"key": key})
    existing = conn.execute(text("""
        SELECT id,child_id FROM agent_dispatch WHERE org_id=:org AND classroom_id=:room
          AND source_kind=:kind AND source_id=:source AND input_version=:version AND seq IS NULL
    """), params).mappings().one_or_none()
    if existing:
        if existing["child_id"] != scope.child_id:
            raise ValueError("입력의 아이가 달라요")
        return existing["id"]
    dispatch_id = conn.scalar(text("""
        INSERT INTO agent_dispatch(org_id,incident_id,input_version,source_kind,source_id,
                                   classroom_id,child_id,teacher_id,trace_id)
        VALUES (:org,:incident,:version,:kind,:source,:room,:child,:teacher,:trace)
        ON CONFLICT (org_id,incident_id,input_version,seq,work_type) DO NOTHING RETURNING id
    """), params)
    if dispatch_id is None:
        raise ValueError("다른 입력에 쓰인 사건과 판이에요")
    return dispatch_id


def hand_over(conn: Connection, org_id: UUID, incident_ids: list[UUID], old: UUID | None, new: UUID | None) -> None:
    """반 담당이 바뀐 보호자 글의 배정을 새 담당에게 옮긴다. 원장이 다른 선생님에게 맡긴 배정은 그대로 둔다."""
    conn.execute(text("""
        UPDATE agent_dispatch SET teacher_id=:new,updated_at=clock_timestamp() WHERE org_id=:org
          AND source_kind='request' AND incident_id=ANY(:ids) AND teacher_id IS NOT DISTINCT FROM CAST(:old AS uuid)
    """), dict(org=org_id, ids=incident_ids, old=old, new=new))


def waiting(conn: Connection, kind: str, source_id: UUID) -> UUID | None:
    """등록했지만 아직 아무도 잡지 않은 사건의 분류 행"""
    return conn.scalar(text("""
        SELECT id FROM agent_dispatch WHERE source_kind=:kind AND source_id=:id AND seq IS NULL
          AND status='open' AND lease_until IS NULL
    """), dict(kind=kind, id=str(source_id)))


def hand_over_prep(conn: Connection, org_id: UUID, booking_id: UUID, teacher_id: UUID) -> None:
    """넘긴 예약의 상담 준비 배정을 새 담임에게 옮긴다. 아직 안 만든 준비도 새 담임 것으로 만들어진다."""
    conn.execute(text("""
        UPDATE agent_dispatch SET teacher_id=:teacher,updated_at=clock_timestamp()
        WHERE org_id=:org AND source_kind='consult_prep' AND source_id=:key AND teacher_id IS DISTINCT FROM :teacher
    """), dict(org=org_id, key=str(booking_id), teacher=teacher_id))


def hand_over_dispatches(conn: Connection, org_id: UUID, dispatch_ids: list[UUID], teacher_id: UUID) -> None:
    """담당을 바꾼 카드에 연결된 배정의 담당자를 새 담당으로 갱신한다."""
    if not dispatch_ids:
        return
    conn.execute(text("""
        UPDATE agent_dispatch SET teacher_id=:target,updated_at=clock_timestamp()
        WHERE org_id=:org AND id=ANY(:ids)
    """), dict(org=org_id, target=teacher_id, ids=list(dispatch_ids)))


def enqueue_document(conn: Connection, org_id: UUID, document_id: UUID, kind: str) -> UUID | None:
    """자료 한 판에 한 번 하는 일. 판은 안 바뀌어서 그 ID가 곧 사건이고, 이미 등록했으면 None이다. 반·아이·담임이 없다."""
    key = uuid5(document_id, kind)
    return conn.scalar(text("""
        INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,source_kind,source_id,trace_id)
        VALUES (:org,:key,1,1,:kind,:role,:kind,:doc,:trace)
        ON CONFLICT (org_id,incident_id,input_version,seq,work_type) DO NOTHING RETURNING id
    """), dict(org=org_id, key=key, kind=kind, role=ROUTES[kind], doc=str(document_id),
               trace=active_trace_id.get() or str(key)))


def enqueue_correction(conn, org_id, check_id, document_id, room, teacher):
    key = uuid5(check_id, str(room))
    dispatch = conn.scalar(text("""
        INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,source_kind,source_id,
                                   classroom_id,teacher_id,trace_id)
        VALUES (:org,:key,1,1,'correction','reply','event_check',:doc,:room,:teacher,:trace)
        ON CONFLICT (org_id,incident_id,input_version,seq,work_type) DO NOTHING RETURNING id
    """), dict(org=org_id, key=key, doc=document_id, room=room, teacher=teacher, trace=str(check_id)))
    if dispatch:
        events.record(conn, dict(org_id=org_id, id=None), "checked", dispatch_id=str(dispatch), shared_check=str(check_id))
    return dispatch


def reopen_dispatch(conn: Connection, org_id: UUID, dispatch_id: UUID) -> bool:
    """사람의 재점검 결정으로 닫힌 배정을 다시 열고 이전 선점 번호를 폐기한다."""
    row = conn.execute(text("""
        UPDATE agent_dispatch SET status='open',attempt=attempt+1,updated_at=clock_timestamp()
        WHERE org_id=:org AND id=:id AND status<>'open' AND lease_until IS NULL
        RETURNING *
    """), dict(org=org_id, id=dispatch_id)).mappings().one_or_none()
    if row:
        _record(conn, row, "checked", retry_reset=True)
    return row is not None


def close_unclaimed(conn: Connection, org_id: UUID, dispatch_ids: list[UUID]) -> None:
    """선점되지 않은 열린 배정만 닫는다. 선점 중인 워커는 lease를 유지해 스스로 정리하게 둔다."""
    if not dispatch_ids:
        return
    conn.execute(text("""
        UPDATE agent_dispatch SET status='done',updated_at=clock_timestamp()
        WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[])) AND status='open' AND lease_until IS NULL
    """), dict(org=org_id, ids=list(dispatch_ids)))


def _claimed(conn, org_id, claim):
    row = get_dispatch(conn, org_id, claim.dispatch_id, lock=True)
    if (row["status"] != "open" or row["attempt"] != claim.attempt or row["lease_until"] is None
            or row["lease_until"] <= conn.scalar(text("SELECT clock_timestamp()"))):
        raise ValueError("유효한 선점이 아니에요")
    return row


def _record(conn, row, action, **detail):
    # 접수 주인이 먼저 잠근 요청만 연결한다. 비접수 사건은 배정 ID로 추적한다.
    request_id = row["source_id"] if row["source_kind"] == "request" else None
    events.record(conn, {"org_id": row["org_id"], "id": request_id}, action,
                  trace_id=row["trace_id"], dispatch_id=str(row["id"]), attempt=row["attempt"], **detail)


def _finish(conn, row, status, **detail):
    status = conn.scalar(text("""
        UPDATE agent_dispatch d SET lease_until=NULL, updated_at=clock_timestamp(),
            status=CASE WHEN :status='done' AND EXISTS (
                SELECT FROM agent_holds WHERE org_id=d.org_id AND dispatch_id=d.id AND released_at IS NULL
            ) THEN 'held' ELSE :status END
        WHERE org_id=:org_id AND id=:id RETURNING status
    """), dict(row, status=status))
    _record(conn, row, "assigned" if row["seq"] is None else "checked", dispatch_status=status, **detail)


def register_items(conn: Connection, org_id: UUID, claim: Claim, items: tuple[WorkItem, ...]) -> list[UUID]:
    """분류는 등록과 동시에 닫는다. 담당 보고에 따른 추가 배정은 원 항목의 complete와 함께 호출한다."""
    row = _claimed(conn, org_id, claim)
    ids = {}
    for item in sorted(items, key=lambda i: (i.seq, i.work_type)):
        start, end = item.evidence_span or (None, None)
        params = dict(row, seq=item.seq, work_type=item.work_type, role=ROUTES[item.work_type], start=start, end=end)
        item_id = conn.scalar(text("""
            INSERT INTO agent_dispatch(org_id,incident_id,input_version,source_kind,source_id,trace_id,
                classroom_id,child_id,teacher_id,seq,work_type,role,evidence_start,evidence_end)
            VALUES (:org_id,:incident_id,:input_version,:source_kind,:source_id,:trace_id,
                :classroom_id,:child_id,:teacher_id,:seq,:work_type,:role,:start,:end)
            ON CONFLICT (org_id,incident_id,input_version,seq,work_type) DO NOTHING RETURNING id
        """), params)
        if item_id is None:
            item_id = conn.scalar(text("""
                SELECT id FROM agent_dispatch WHERE org_id=:org_id AND incident_id=:incident_id
                  AND input_version=:input_version AND seq=:seq AND work_type=:work_type
                  AND evidence_start IS NOT DISTINCT FROM :start AND evidence_end IS NOT DISTINCT FROM :end
            """), params)
            if item_id is None:
                raise ValueError("이미 등록한 항목의 근거가 달라요")
        ids[item] = item_id
    if row["seq"] is None:
        _finish(conn, row, "done")
    return [ids[item] for item in items]


def list_items(conn: Connection, org_id: UUID, incident_id: UUID, input_version: int) -> list[dict]:
    return [dict(row) for row in conn.execute(text("""
        SELECT * FROM agent_dispatch WHERE org_id=:org AND incident_id=:incident AND input_version=:version
          AND seq IS NOT NULL AND status='open' ORDER BY seq,work_type
    """), dict(org=org_id, incident=incident_id, version=input_version)).mappings()]


def complete(conn: Connection, org_id: UUID, claim: Claim, result: RoleResult) -> None:
    _complete(conn, org_id, claim, result,
              "escalated" if any(r.needed == "human" for r in result.reports) else "done")


def fail(conn: Connection, org_id: UUID, claim: Claim, result: RoleResult) -> None:
    """실패 항목의 선점을 닫는다. 사람 인계 카드와 같은 트랜잭션에서 호출한다."""
    _complete(conn, org_id, claim, result, "failed")


def _complete(conn, org_id, claim, result, status):
    row = _claimed(conn, org_id, claim)
    item = result.item
    if (item.seq, item.work_type, *(item.evidence_span or (None, None))) != (
            row["seq"], row["work_type"], row["evidence_start"], row["evidence_end"]):
        raise ValueError("선점한 항목과 결과가 달라요")
    for hold in result.holds:
        _insert_hold(conn, row, hold, result.audit.get("error_type"))
    _finish(conn, row, status, **flow_audit.item_detail(row, result))


def _insert_hold(conn, row, hold, error=None):
    params = dict(row, code=hold.code.value, reason=mask_sensitive(hold.reason),
                  evidence=json.dumps(mask_nested(list(hold.evidence)), default=str))
    hold_id = conn.scalar(text("""
        INSERT INTO agent_holds(org_id,dispatch_id,code,reason,evidence)
        VALUES (:org_id,:id,:code,:reason,CAST(:evidence AS jsonb))
        ON CONFLICT (org_id,dispatch_id,code) WHERE released_at IS NULL DO NOTHING RETURNING id
    """), params)
    if hold_id is None:
        return conn.execute(text("""
            SELECT id FROM agent_holds WHERE org_id=:org_id AND dispatch_id=:id AND code=:code AND released_at IS NULL
        """), params).scalar_one()
    _record(conn, row, "held", hold_id=str(hold_id), code=hold.code.value,
            **({"error_type": error} if hold.code == "H2" and error else {}))
    return hold_id


def add_hold(conn: Connection, org_id: UUID, dispatch_id: UUID, hold: Hold) -> UUID:
    row = get_dispatch(conn, org_id, dispatch_id, lock=True)
    hold_id = _insert_hold(conn, row, hold)
    # H6 불확실 등은 보류를 기록해도 배정 자체는 수행한다.
    if row["status"] == "done":
        conn.execute(text("""
            UPDATE agent_dispatch SET status='held', updated_at=clock_timestamp() WHERE org_id=:org_id AND id=:id
        """), row)
    return hold_id


def release_hold(conn: Connection, org_id: UUID, hold_id: UUID, released_by: UUID, *, reason: str = "manual") -> None:
    params = dict(org=org_id, hold=hold_id, actor=released_by)
    dispatch_id = conn.scalar(text("SELECT dispatch_id FROM agent_holds WHERE org_id=:org AND id=:hold"), params)
    if dispatch_id is None:
        raise LookupError("보류를 찾을 수 없어요")
    row = get_dispatch(conn, org_id, dispatch_id, lock=True)
    if conn.scalar(text("""
        UPDATE agent_holds SET released_by=:actor,released_at=clock_timestamp()
        WHERE org_id=:org AND id=:hold AND released_at IS NULL RETURNING id
    """), params):
        conn.execute(text("""
            UPDATE agent_dispatch SET status='done', updated_at=clock_timestamp()
            WHERE org_id=:org_id AND id=:id AND status='held' AND NOT EXISTS (
                SELECT FROM agent_holds WHERE org_id=:org_id AND dispatch_id=:id AND released_at IS NULL)
        """), row)
        _record(conn, row, "resumed", actor_type="user", actor_id=released_by, hold_id=str(hold_id),
                release_reason=review_audit.release(reason))


# 접수 종류와 달라 선생님이 자기 접수로 이어 가야 하는 문의·상담 부탁(d). 문의와 민원은 같은 답장 카드가 맡으므로 뺀다.
# 상담 접수 한 건은 시간을 한 번만 잡아서, 한 글에서 따로 부탁한 둘째 상담부터도 여기에 든다.
ASK = """(d.source_kind='request' AND d.work_type IN ('inquiry','consultation') AND EXISTS (
    SELECT FROM requests q WHERE (q.org_id,q.id)=(d.org_id,d.incident_id) AND CASE
      WHEN q.type=d.work_type THEN q.type='consultation' AND EXISTS (
        SELECT FROM agent_dispatch b WHERE b.seq<d.seq
          AND (b.org_id,b.incident_id,b.input_version,b.work_type)=(d.org_id,d.incident_id,d.input_version,d.work_type))
      ELSE d.work_type='consultation' OR q.type<>'complaint' END))"""
# 이어 간 뒤에도 열린 것으로 본다(두 번 눌러도 같은 접수를 돌려준다). 보호자가 거두거나 바꾼 부탁만 닫힌다(cards.close_ask).
OPEN_ASK = f"""({ASK} AND NOT EXISTS (SELECT FROM agent_reviews x
    WHERE (x.org_id,x.dispatch_id)=(d.org_id,d.id) AND x.kind<>'director_report' AND x.status='rejected'))"""


def is_ask(conn: Connection, org_id: UUID, dispatch_id: UUID, *, still_open: bool = False) -> bool:
    return bool(conn.scalar(text(f"SELECT {OPEN_ASK if still_open else ASK} FROM agent_dispatch d WHERE d.org_id=:org AND d.id=:id"),
                            dict(org=org_id, id=dispatch_id)))


def waiting_asks(conn: Connection, org_id: UUID, incident_id: UUID, before: int) -> list[dict]:
    """앞 판에서 담임에게 남겼고 아직 이어 가지도 닫지도 않은 부탁. 위험을 정하지 않은 부탁은 새 글로 닫지 않게 뺀다."""
    return [dict(row) for row in conn.execute(text(f"""
        SELECT d.id,d.work_type,d.evidence_start,d.evidence_end,
               (SELECT e.detail->'flags'->'consultation_spans' FROM events e
                WHERE e.org_id=d.org_id AND e.request_id=d.incident_id AND e.action='assigned'
                  AND e.detail->>'dispatch_id'=d.id::text AND e.detail ? 'flags'
                ORDER BY e.id DESC LIMIT 1) AS consultation_spans FROM agent_dispatch d
        WHERE d.org_id=:org AND d.incident_id=:incident AND d.input_version<:before AND d.evidence_start IS NOT NULL
          AND d.followup_request_id IS NULL AND {OPEN_ASK}
          AND NOT EXISTS (SELECT FROM agent_holds h WHERE (h.org_id,h.dispatch_id)=(d.org_id,d.id) AND h.released_at IS NULL
            AND h.code<>'H3')
          AND EXISTS (SELECT FROM agent_reviews r WHERE (r.org_id,r.dispatch_id)=(d.org_id,d.id) AND r.kind<>'director_report'
            AND (SELECT e.detail->>'review_action' FROM events e WHERE (e.org_id,e.request_id)=(r.org_id,d.incident_id) AND e.action='checked'
                   AND e.detail->>'review_id'=r.id::text AND e.detail ? 'review_result' ORDER BY e.id DESC LIMIT 1)
                IS DISTINCT FROM 'confirm')
        ORDER BY d.input_version,d.seq
    """), dict(org=org_id, incident=incident_id, before=before)).mappings()]


def link_followup(conn: Connection, org_id: UUID, dispatch_id: UUID, request_id: UUID) -> None:
    """접수 주인이 교사 확인과 대상 검사를 거쳐 만든 요청을 항목에 한 번만 연결한다."""
    row = get_dispatch(conn, org_id, dispatch_id, lock=True)
    if row["seq"] is None or (row["source_kind"] == "request" and row["source_id"] == str(request_id)):
        raise ValueError("후속 요청을 연결할 수 없어요")
    if row["followup_request_id"] is None:
        conn.execute(text("""
            UPDATE agent_dispatch SET followup_request_id=:request, updated_at=clock_timestamp()
            WHERE org_id=:org_id AND id=:id
        """), dict(row, request=request_id))
        _record(conn, row, "assigned", followup_request_id=str(request_id))
    elif row["followup_request_id"] != request_id:
        raise ValueError("이미 다른 후속 요청이 연결됐어요")
