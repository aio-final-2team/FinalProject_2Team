"""DB 운영자용. PYTHONPATH=apps/api DATA_BACKEND=db python -m tools.insights.edit_insights 원장UUID"""

import argparse
import json
from datetime import date
from uuid import UUID

from sqlalchemy import text

from app.core import access_log, config, users
from app.core.db import transaction
from app.core.errors import ApiError
from app.modules.audit.insights import edit_insights, start_of_day


def preferences(org_id, since):
    """승인본별 가장 최근의 명시적인 판정만 센다. 기억을 조회했다는 사실로 반영을 추정하지 않는다."""
    with transaction() as conn:
        return dict(conn.execute(text("""
            WITH judged AS (
                SELECT DISTINCT ON (target_id) criteria->'preference_applicable' AS applicable,
                       criteria->'preference_applied' AS applied
                FROM ai_eval_scores
                WHERE org_id=:org AND created_at>=:since AND feature='reply' AND target_type='approved_reply'
                  AND jsonb_typeof(criteria->'preference_applicable')='boolean'
                  AND jsonb_typeof(criteria->'preference_applied')='boolean'
                ORDER BY target_id, created_at DESC, id DESC
            )
            SELECT count(*) AS judged, count(*) FILTER (WHERE applicable='true'::jsonb) AS applicable,
                   count(*) FILTER (WHERE applicable='true'::jsonb AND applied='true'::jsonb) AS applied
            FROM judged
        """), dict(org=org_id, since=since)).mappings().one())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("director", type=UUID)
    parser.add_argument("--since", type=date.fromisoformat, help="한국 시각 시작일 YYYY-MM-DD")
    parser.add_argument("--classroom-id", type=UUID, help="수정량에만 적용할 반")
    args = parser.parse_args(argv)
    if config.settings.data_backend != "db":
        parser.error("DB 모드에서 실행해 주세요.")
    user = users.get_user(args.director)
    if not user or not user.is_active:
        parser.error("활성 원장 계정이 필요해요.")
    try:
        result = edit_insights(user, args.since, args.classroom_id)
    except ApiError as error:
        parser.error(error.code)
    access_log.record_access(user=user, action="admin", resource_type="insights.edits")
    print(json.dumps(dict(edits=result.model_dump(mode="json"),
                          org_preferences=preferences(user.org_id, start_of_day(args.since)))))


if __name__ == "__main__":
    main()
