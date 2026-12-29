"""확인된 옛 돌봄 메모의 분류·품목을 보충해요. --apply 없이 실행하면 대상 수만 세요."""

import argparse
import json
import os
from collections import Counter

from sqlalchemy import text

from app.core.db import transaction
from app.modules.memories.memories import CURRENT_MEMORY, complete_care_note, needs_classification


def run(*, apply=False):
    if apply and not os.getenv("LLM_MODEL_MEMORY", "").strip():
        raise ValueError("LLM_MODEL_MEMORY 설정이 필요해요")
    counts = Counter(target=0, updated=0, unknown=0, skipped=0, failed=0)
    last = 0
    while True:
        with transaction() as connection:
            rows = connection.execute(text(f"""
                SELECT m.id,m.structured,m.content FROM memories m
                WHERE m.kind='care_note' AND m.confirm_status='confirmed' AND {CURRENT_MEMORY}
                  AND m.id>:last ORDER BY m.id LIMIT 100
            """), {"last": last}).mappings().all()
        if not rows:
            return dict(counts)
        last = rows[-1]["id"]
        for row in rows:
            if not needs_classification(row["structured"], row["content"]):
                continue
            counts["target"] += 1
            if apply:
                try:
                    counts[complete_care_note(row["id"])] += 1
                except Exception:
                    counts["failed"] += 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    result = run(apply=parser.parse_args().apply)
    print(json.dumps(result))
    raise SystemExit(1 if result["failed"] else 0)
