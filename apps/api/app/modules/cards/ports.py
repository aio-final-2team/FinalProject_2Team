"""감독 내부의 카드 조회. 배정과 접수는 각 주인의 창구로 읽는다."""

from app.core.pii_fields import pii_json

from uuid import UUID

from sqlalchemy.engine import Connection

from agents.graphs.work_types import WorkType
from app.core.errors import ApiError
from app.modules.orchestration.interfaces import Scope


def dispatch(conn, org_id, dispatch_id, *, lock=False):
    from app.modules.orchestration.store import get_dispatch

    return get_dispatch(conn, org_id, dispatch_id, lock=lock)


def request(conn, org_id, request_id, *, lock=False):
    from app.modules.requests.ports import get_request

    return get_request(conn, org_id, request_id, lock=lock)


def get_card(conn: Connection, org_id: UUID, card_id: UUID, *, lock: bool = False) -> dict:
    sql = "SELECT * FROM cards WHERE org_id=:org AND id=:id"
    row = conn.execute(pii_json(sql + (" FOR NO KEY UPDATE" if lock else ""), reads=('cards.draft', 'cards.check_result')),
                       dict(org=org_id, id=card_id)).mappings().one_or_none()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    return dict(row)


def request_id(item):
    if item["followup_request_id"]:
        return item["followup_request_id"]
    if item["source_kind"] == "request":
        return UUID(str(item["source_id"]))


def open_cards(conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType) -> list[dict]:
    """A 항목의 가린 검토안만 제공한다. 공개 카드의 실제 종료 상태도 확인한다."""
    if org_id != scope.org_id:
        raise ApiError(404, "NOT_FOUND")
    rows = conn.execute(pii_json("""
        SELECT r.dispatch_id,r.id,r.kind,r.status,r.version,r.purpose,r.payload AS draft
        FROM agent_reviews r LEFT JOIN cards c ON (c.id,c.org_id)=(r.card_id,r.org_id)
        WHERE r.org_id=:org AND r.classroom_id=:room
          AND (CAST(:child AS uuid) IS NULL OR r.child_id=:child)
          AND r.status IN ('unassigned','pending','in_review','on_hold')
          AND (c.id IS NULL OR c.status IN ('unassigned','pending','in_review','on_hold'))
        ORDER BY r.created_at,r.id
    """, reads=('draft=agent_reviews.payload',)), dict(org=org_id, room=scope.classroom_id, child=scope.child_id)).mappings()
    result = []
    for row in rows:
        item = dispatch(conn, org_id, row["dispatch_id"])
        if item["work_type"] != work_type:
            continue
        if work_type in ("consult_prep", "consult_summary") and item["teacher_id"] != scope.actor_id:
            continue
        if scope.guardian_id:
            rid = request_id(item)
            if row["kind"] == "director_report" or not rid or request(conn, org_id, rid)["requester_id"] != scope.guardian_id:
                continue
        result.append(dict(row))
    return result
