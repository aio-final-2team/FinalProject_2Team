"""이 기능 전에 올린 자료를 오래된 순서로 일정을 읽고 서로 맞춰 본다. 다르게 적혔다고 세워 둔 자료는 풀어서 쓴다.
기본은 원마다 건수만 보여 주고 아무것도 안 바꾼다. --apply로 실행한다. 두 번 돌려도 이미 끝낸 자료는 건너뛴다."""

import argparse
import json
from collections import Counter
from uuid import UUID

from sqlalchemy import text

from app.core.db import transaction
from app.modules.documents import compare_jobs
from app.modules.orchestration.entry import run_dispatch
from app.modules.orchestration.store import enqueue_document, reopen_dispatch


def backfill(org=None, document=None, *, apply=False):
    with transaction() as conn:
        documents = conn.execute(text("""
            SELECT d.org_id,o.name,d.id,d.status,
                EXISTS (SELECT FROM document_classrooms WHERE document_id=d.id) AS for_rooms,
                (SELECT count(*) FROM agent_dispatch WHERE org_id=d.org_id AND source_kind=ANY(:kinds)
                    AND source_id=d.id::text)=cardinality(CAST(:kinds AS text[])) AS known
            FROM documents d JOIN organizations o ON o.id=d.org_id
            WHERE d.status IN ('active','conflict_pending') AND d.ingest_status='succeeded'
              AND d.source IN ('uploaded','virtual') AND (d.effective_to IS NULL OR d.effective_to>=:today)
              AND (CAST(:org AS uuid) IS NULL OR d.org_id=:org) AND (CAST(:doc AS uuid) IS NULL OR d.id=:doc)
            ORDER BY d.org_id,d.created_at,d.id
        """), dict(org=org, doc=document, today=compare_jobs.today(), kinds=list(compare_jobs.JOBS))).all()
    # 원마다: 쓰는 자료 수, 이번에 AI로 읽고 맞춰 볼 수, 세워 뒀다가 풀 수, 반 자료 수(둘 다 반 자료면 담임에게 알림이 간다)
    counts = {d.org_id: Counter(total=0, waiting=0, released=0, for_rooms=0) for d in documents}
    for d in documents:
        counts[d.org_id].update(total=1, waiting=not d.known, released=d.status == "conflict_pending", for_rooms=d.for_rooms)
    for d in documents if apply else ():
        with transaction() as conn:
            if d.status == "conflict_pending":
                conn.execute(text("UPDATE documents SET status='active' WHERE org_id=:org AND id=:doc"),
                             dict(org=d.org_id, doc=d.id))
            read, job = (enqueue_document(conn, d.org_id, d.id, kind) for kind in compare_jobs.JOBS)
            if read and not job:  # 일정을 읽기 전에 맞춰 본 자료는 같은 행사를 묶으러 한 번 더 본다
                reopen_dispatch(conn, d.org_id, conn.scalar(text("""
                    SELECT id FROM agent_dispatch WHERE org_id=:org AND source_kind='doc_compare' AND source_id=:doc
                """), dict(org=d.org_id, doc=str(d.id))))
            job = read or job
        if job:
            run_dispatch(job)
        with transaction() as conn:
            counts[d.org_id][compare_jobs.state(conn, d.org_id, d.id) if job else "existing"] += 1
    if apply:
        from app.maintenance.event_checks import retire
        for owner in counts:
            counts[owner]["retired"] = retire(owner, document, apply=True)["retired"]
    names = {d.org_id: d.name for d in documents}
    return {key: dict(name=names[key], **found) for key, found in counts.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", type=UUID)
    parser.add_argument("--document", type=UUID)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        from app.modules.documents.answer import graph_enabled
        if not graph_enabled():
            parser.error("실제 자료를 읽고 맞춰 보려면 앱의 ANSWER_WRITER=graph 설정이 필요해요")
    for key, found in backfill(args.org, args.document, apply=args.apply).items():
        print(json.dumps(dict(org=str(key), **found), ensure_ascii=False))
