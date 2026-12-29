"""옛 자료를 식단 장부에 한 판씩 옮긴다. 기본은 건수 확인, --apply로 실행한다."""

import argparse
import json
from collections import Counter
from uuid import UUID

from sqlalchemy import text

from app.core.db import transaction
from app.modules.orchestration.entry import run_dispatch
from app.modules.orchestration.store import enqueue_document


def backfill(org=None, document=None, *, apply=False, stage="menu"):
    if stage in ("events", "all"):
        from app.maintenance.doc_compare import backfill as events
        moved = events(org, document, apply=apply)
        if stage == "events":
            return {str(key): found for key, found in moved.items()}
    with transaction() as conn:
        documents = conn.execute(text("""
            SELECT d.org_id,d.id,EXISTS(SELECT FROM menu_book b
                WHERE (b.org_id,b.document_id)=(d.org_id,d.id)) AS done
            FROM documents d WHERE d.status='active' AND d.ingest_status='succeeded'
              AND d.source IN ('uploaded','virtual') AND (CAST(:org AS uuid) IS NULL OR d.org_id=:org)
              AND (CAST(:doc AS uuid) IS NULL OR d.id=:doc)
            ORDER BY d.org_id,d.created_at,d.id
        """), dict(org=org, doc=document)).all()
    counts = Counter(total=len(documents))
    for owner, key, done in documents:
        if done or not apply:
            counts["existing" if done else "new"] += 1
            continue
        with transaction() as conn:
            job = enqueue_document(conn, owner, key, "menu_read")
        if not job:
            counts["already_queued"] += 1
            continue
        run_dispatch(job)
        with transaction() as conn:
            states = set(conn.scalars(text("""
                SELECT status FROM menu_book WHERE org_id=:org AND document_id=:doc
            """), dict(org=owner, doc=key)))
        counts.update(states or {"in_progress"})
    return dict(counts, **({"events": {str(key): found for key, found in moved.items()}} if stage == "all" else {}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", type=UUID)
    parser.add_argument("--document", type=UUID)
    parser.add_argument("--stage", choices=("menu", "events", "all"), default="menu")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        from app.modules.documents.answer import graph_enabled
        if not graph_enabled():
            parser.error("실제 자료를 옮기려면 앱의 ANSWER_WRITER=graph 설정이 필요해요")
    print(json.dumps(backfill(args.org, args.document, apply=args.apply, stage=args.stage), sort_keys=True))
