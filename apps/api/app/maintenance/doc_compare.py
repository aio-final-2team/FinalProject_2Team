"""이 기능 전에 올린 자료를 오래된 순서로 서로 맞춰 본다. 다르게 적혔다고 세워 둔 자료는 풀어서 쓴다.
기본은 건수 확인, --apply로 실행한다. 두 번 돌려도 이미 맞춰 본 자료는 건너뛴다."""

import argparse
import json
from collections import Counter
from uuid import UUID

from sqlalchemy import text

from app.core.db import transaction
from app.modules.documents import compare_jobs
from app.modules.orchestration.entry import run_dispatch
from app.modules.orchestration.store import enqueue_document


def backfill(org=None, document=None, *, apply=False):
    with transaction() as conn:
        documents = conn.execute(text("""
            SELECT d.org_id,d.id,d.status FROM documents d
            WHERE d.status IN ('active','conflict_pending') AND d.ingest_status='succeeded'
              AND d.source IN ('uploaded','virtual') AND (d.effective_to IS NULL OR d.effective_to>=:today)
              AND (CAST(:org AS uuid) IS NULL OR d.org_id=:org) AND (CAST(:doc AS uuid) IS NULL OR d.id=:doc)
            ORDER BY d.org_id,d.created_at,d.id
        """), dict(org=org, doc=document, today=compare_jobs.today())).all()
    counts = Counter(total=len(documents), released=sum(d.status == "conflict_pending" for d in documents))
    for owner, key, status in documents:
        if not apply:
            continue
        with transaction() as conn:
            if status == "conflict_pending":
                conn.execute(text("UPDATE documents SET status='active' WHERE org_id=:org AND id=:doc"),
                             dict(org=owner, doc=key))
            job = enqueue_document(conn, owner, key, "doc_compare")
        if job:
            run_dispatch(job)
        with transaction() as conn:
            counts[compare_jobs.state(conn, owner, key) if job else "existing"] += 1
    return dict(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", type=UUID)
    parser.add_argument("--document", type=UUID)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        from app.modules.documents.answer import graph_enabled
        if not graph_enabled():
            parser.error("실제 자료를 맞춰 보려면 앱의 ANSWER_WRITER=graph 설정이 필요해요")
    print(json.dumps(backfill(args.org, args.document, apply=args.apply), sort_keys=True))
