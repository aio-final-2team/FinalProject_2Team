"""선점 트랜잭션을 끝낸 뒤 외부 호출을 하고, 저장할 때 선점 번호를 다시 검사한다."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.cards import audit as review_audit
from app.modules.orchestration.interfaces import Claim


def list_ready(conn: Connection, org_id: UUID) -> list[UUID]:
    """등록 커밋 뒤 전달 전 종료되거나 선점이 롤백된 분류·항목도 찾는다. 실행 전 claim 필수."""
    return list(conn.scalars(text("""
        SELECT id FROM agent_dispatch
        WHERE org_id=:org AND status='open' AND lease_until IS NULL ORDER BY id
    """), {"org": org_id}))


def claim(conn: Connection, org_id: UUID, dispatch_id: UUID, lease_until: datetime) -> Claim | None:
    # 최초 실행은 1번, 재실행 번호는 회수 시점에 이미 올려 둔다.
    attempt = conn.scalar(text("""
        WITH candidate AS (
            SELECT id FROM agent_dispatch
            WHERE org_id=:org AND id=:id AND status='open' AND lease_until IS NULL
              AND :until > clock_timestamp()
            FOR UPDATE SKIP LOCKED
        )
        UPDATE agent_dispatch d SET lease_until=:until, attempt=greatest(attempt,1), updated_at=clock_timestamp()
        FROM candidate c WHERE d.id=c.id RETURNING d.attempt
    """), dict(org=org_id, id=dispatch_id, until=lease_until))
    return Claim(dispatch_id, attempt) if attempt is not None else None


def recover_expired(conn: Connection, org_id: UUID, now: datetime) -> list[UUID]:
    """만료 건만 회수한다. 커밋 뒤 재전달하며 재선점 전에도 지난 실행은 무효다."""
    return review_audit.recovered(conn, conn.execute(text("""
        WITH expired AS (
            SELECT id FROM agent_dispatch
            WHERE org_id=:org AND status='open' AND lease_until <= :now
            ORDER BY id FOR UPDATE SKIP LOCKED
        ), recovered AS (
            UPDATE agent_dispatch d SET lease_until=NULL, attempt=attempt+1, updated_at=clock_timestamp()
            FROM expired e WHERE e.id=d.id RETURNING d.id,d.org_id,d.source_id,d.source_kind,d.trace_id,d.attempt
        )
        SELECT * FROM recovered ORDER BY id
    """), dict(org=org_id, now=now)).mappings())
