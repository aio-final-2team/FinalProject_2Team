"""장부로 옮긴 자료의 옛 행사 점검과 검토만 닫는다. 기본은 건수 조회이며 --apply 때만 바꾼다."""

import argparse
import json
from uuid import UUID

from sqlalchemy import text

from app.core.db import transaction
from app.modules.requests.events import record


def retire(org=None, document=None, *, apply=False):
    with transaction() as conn:
        # 읽기와 맞춰 보기가 끝난 자료만. 새 정정은 shared_check가 선택한 자료 엇갈림을 가리키므로 보존한다.
        rows = conn.execute(text("""
            SELECT d.id,d.org_id FROM agent_dispatch d WHERE d.source_kind='event_check'
              AND (CAST(:org AS uuid) IS NULL OR d.org_id=:org)
              AND (CAST(:doc AS text) IS NULL OR d.source_id=CAST(:doc AS text))
              AND EXISTS(SELECT FROM agent_dispatch r WHERE r.org_id=d.org_id AND r.source_id=d.source_id
                         AND r.source_kind='event_read' AND r.status='done')
              AND EXISTS(SELECT FROM agent_dispatch r WHERE r.org_id=d.org_id AND r.source_id=d.source_id
                         AND r.source_kind='doc_compare' AND r.status='done')
              AND NOT EXISTS(SELECT FROM events e JOIN event_checks c ON c.id::text=e.detail->>'shared_check'
                             AND c.org_id=e.org_id WHERE e.org_id=d.org_id AND e.action='checked'
                             AND e.detail->>'dispatch_id'=d.id::text AND c.classroom_id IS NULL AND c.choice IS NOT NULL)
              AND (d.status<>'done' OR EXISTS(SELECT FROM agent_reviews r WHERE r.dispatch_id=d.id
                   AND r.status IN ('pending','unassigned','in_review','on_hold')))
            ORDER BY d.org_id,d.id
        """), dict(org=org, doc=document)).all()
        for key, owner in rows if apply else ():
            args = dict(id=key, org=owner)
            conn.execute(text("""UPDATE agent_dispatch SET status='done',lease_until=NULL,attempt=attempt+1,
                              updated_at=clock_timestamp() WHERE org_id=:org AND id=:id"""), args)
            conn.execute(text("""UPDATE agent_reviews SET status='done',version=version+1,updated_at=clock_timestamp()
                              WHERE org_id=:org AND dispatch_id=:id AND status IN ('pending','unassigned','in_review','on_hold')"""), args)
            conn.execute(text("""UPDATE event_checks SET resolved_at=clock_timestamp()
                              WHERE org_id=:org AND dispatch_id=:id AND classroom_id IS NOT NULL AND resolved_at IS NULL"""), args)
            record(conn, dict(org_id=owner, id=None), "checked", dispatch_id=str(key), reason="장부로 옮김", retired=True)
        return dict(waiting=len(rows), retired=len(rows) if apply else 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", type=UUID)
    parser.add_argument("--document", type=UUID)
    parser.add_argument("--backfill", action="store_true", help="일정 읽기·자료 맞춰 보기 뒤 옛 점검을 닫아요")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.backfill:
        from app.maintenance.doc_compare import backfill
        backfill(args.org, args.document, apply=args.apply)
    print(json.dumps(retire(args.org, args.document, apply=args.apply), ensure_ascii=False))
