"""접수 주인 조회. 감독이 만든 범위로 같은 원·반 안의 요청만 읽는다."""

from collections import defaultdict
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.constants import CARE_REQUEST_TYPES
from app.core.log_policy import visible_events
from app.core.request_rules import classify, RECLASSIFY_TYPES
from app.modules.documents.tools import DAYS_BEFORE, RECORD_DAYS
from app.modules.orchestration.interfaces import Scope


def get_request(conn: Connection, org_id: UUID, request_id: UUID, *, lock: bool = False) -> dict:
    sql = "SELECT * FROM requests WHERE org_id=:org AND id=:id"
    row = conn.execute(text(sql + (" FOR NO KEY UPDATE" if lock else "")),
                       dict(org=org_id, id=request_id)).mappings().one_or_none()
    if not row:
        raise LookupError("요청을 찾을 수 없어요")
    return dict(row)


def get_requests(conn: Connection, org_id: UUID, request_ids) -> dict[UUID, dict]:
    """목록 화면용. 요청 여러 건을 한 번에 읽어요."""
    rows = conn.execute(text("SELECT * FROM requests WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[]))"),
                        dict(org=org_id, ids=[str(i) for i in request_ids])).mappings()
    return {row["id"]: dict(row) for row in rows}


def messages(conn: Connection, org_id: UUID, request_id: UUID) -> list[dict]:
    """AI와 업무 처리에는 작성자 이름을 싣지 않아요."""
    return [dict(row) for row in conn.execute(text("""
        SELECT m.id,m.sender_type,CASE WHEN m.sender_type='user' THEN u.role END AS sender_role,m.body,m.created_at
        FROM request_messages m LEFT JOIN users u ON (u.id,u.org_id)=(m.sender_id,m.org_id)
        WHERE m.request_id=:id AND m.org_id=:org ORDER BY m.id
    """), dict(org=org_id, id=request_id)).mappings()]


def display_messages(conn: Connection, org_id: UUID, request_id: UUID, viewer_id: UUID) -> list[dict]:
    """권한을 확인한 상세 화면에서만 작성자 표시 이름을 붙여요."""
    return [dict(row) for row in conn.execute(text("""
        SELECT m.id,m.sender_type,CASE WHEN m.sender_type='user' THEN u.role END AS sender_role,m.body,m.created_at,
            CASE WHEN m.sender_type='user' THEN CASE WHEN m.sender_id=:viewer THEN '나' ELSE u.display_name END END AS sender_label
        FROM request_messages m LEFT JOIN users u ON (u.id,u.org_id)=(m.sender_id,m.org_id)
        WHERE m.request_id=:id AND m.org_id=:org ORDER BY m.id
    """), dict(org=org_id, id=request_id, viewer=viewer_id)).mappings()]


def latest_parent_version(rows: list[dict]) -> int | None:
    """교직원 회신과 에이전트 안내는 보호자 입력 판을 올리지 않는다."""
    return max((row["id"] for row in rows if row["sender_role"] == "parent"), default=None)


def _typed_messages(conn, org_id, request_id, types):
    if get_request(conn, org_id, request_id)["type"] not in types:
        raise LookupError("요청 유형이 달라요")
    return messages(conn, org_id, request_id)


def care_messages(conn, org_id, request_id):
    return _typed_messages(conn, org_id, request_id, CARE_REQUEST_TYPES)


def consult_messages(conn, org_id, request_id):
    return _typed_messages(conn, org_id, request_id, ("consultation",))


def inquiry_messages(conn, org_id, request_id):
    return _typed_messages(conn, org_id, request_id, RECLASSIFY_TYPES)


def _rows(conn, org_id, scope, types, *, day=None, since=None):
    if scope.org_id != org_id or (scope.guardian_id and not scope.child_id):
        raise PermissionError("조회 범위가 달라요")
    rows = conn.execute(text(f"""
        SELECT r.id,r.child_id,r.requester_id,r.type,r.body,r.status,r.created_at,r.topic_key,r.care_detail,r.care_date,
            CASE WHEN r.type IN ('medication','pickup') THEN COALESCE((
                SELECT jsonb_agg(jsonb_build_object('action',e.action,'created_at',e.created_at,
                    'detail',e.detail) ORDER BY e.id)
                FROM events e WHERE (e.org_id,e.request_id)=(r.org_id,r.id) AND e.card_id IS NULL
                  AND {visible_events('e')}
            ),'[]') END AS care_history
        FROM requests r WHERE org_id=:org AND classroom_id=:room AND type=ANY(:types)
          AND (CAST(:child AS uuid) IS NULL OR child_id=:child)
          AND (CAST(:parent AS uuid) IS NULL OR requester_id=:parent)
          AND (CAST(:day AS date) IS NULL OR COALESCE(care_date,(created_at AT TIME ZONE 'Asia/Seoul')::date)=:day)
          AND (CAST(:since AS interval) IS NULL OR created_at>=now()-CAST(:since AS interval))
          AND created_at<=now() ORDER BY created_at,id
    """), dict(org=org_id, room=scope.classroom_id, child=scope.child_id, parent=scope.guardian_id,
               day=day, since=since, types=list(types))).mappings()
    return [dict(row) for row in rows]


def legacy_care_requests(conn, req, day):
    from app.modules.requests.care import view

    rows = conn.execute(text("""
        SELECT r.id,r.org_id,r.child_id,r.type,r.body,r.status,r.created_at,r.care_detail,r.care_date FROM requests r
        WHERE r.org_id=:org AND r.child_id=:child AND r.type IN ('medication','pickup')
          AND COALESCE(r.care_date,(r.created_at AT TIME ZONE 'Asia/Seoul')::date)=:day
          AND EXISTS (SELECT 1 FROM child_guardians g WHERE (g.org_id,g.child_id,g.user_id)=(:org,:child,:parent))
        ORDER BY r.created_at DESC,r.id LIMIT 5
    """), dict(org=req["org_id"], child=req["child_id"], parent=req["requester_id"], day=day)).mappings().all()
    return [(row, row["status"] == "rejected" and view(conn, row)["cancelled_by_parent"]) for row in rows]


def care_requests(conn, org_id, scope, day):
    return _rows(conn, org_id, scope, CARE_REQUEST_TYPES, day=day)


def care(conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[dict]:
    """답변 도구에는 돌봄 상세·이력·인계자 신원을 넘기지 않는다."""
    if not scope.child_id or not 0 <= (scope.today - day).days <= RECORD_DAYS:
        raise PermissionError("아이 또는 날짜 범위 밖이에요")
    return [dict(id=str(r["id"]), request_id=str(r["id"]), source="care_request", request_date=str(day), title=r["type"],
                 content=f"{r['body']} (처리: {r['status']})")
            for r in reversed(care_requests(conn, org_id, scope, day)[-5:])]


def consult_requests(conn, org_id, scope):
    return _rows(conn, org_id, scope, ("consultation",))


def inquiries(conn, org_id, scope):
    return _rows(conn, org_id, scope, RECLASSIFY_TYPES)


def group_inquiries(conn: Connection, org_id: UUID, scope: Scope) -> list[dict]:
    groups = defaultdict(list)
    for row in _rows(conn, org_id, scope, ("inquiry",), since=timedelta(days=DAYS_BEFORE)):
        topic = row["topic_key"] or classify("inquiry", row["body"])["topic_key"]
        groups[topic].append(str(row["id"]))
    return [dict(topic=key, count=len(ids), request_ids=ids) for key, ids in sorted(groups.items())]


def open_care(user):
    """이 교직원이 볼 수 있는 아직 안 끝난 투약·귀가 요청. 오래된 것부터."""
    from app.modules.requests.care import listing

    return [row for status in ("received", "assigned") for row in listing(user, None, status, 1, 100, "created_at")["items"]]


def complaint_count(connection, req):
    return connection.scalar(
        text("""SELECT count(*) FROM requests WHERE org_id=:org AND classroom_id=:class
        AND type='complaint' AND topic_key=:topic AND created_at>=now()-interval '30 days' """),
        {"org": req["org_id"], "class": req["classroom_id"], "topic": req["topic_key"]},
    )
