"""[TEST] 사람이 붙인 검수 라벨은 접근 기록 기간만큼 보관한다."""

from sqlalchemy import text

from app.core import log_policy
from app.mock import seed


def test_human_labeled_scores_follow_access_log_retention(seeded_db):
    with seeded_db.begin() as conn:
        for label, days in ((None, 40), ("good", 40), ("good", 800), (None, 5)):
            conn.execute(text("""INSERT INTO ai_eval_scores(org_id,feature,target_type,target_id,judge_model,
                rubric_version,score,human_sample,human_label,created_at)
                VALUES (:org,'daily_note','note',CAST(:days AS text),'test','1',1,:sample,:label,now()-make_interval(days=>:days))"""),
                dict(org=seed.ORG, label=label, days=days, sample=label is not None))
    log_policy.purge_expired()
    with seeded_db.connect() as conn:
        left = {(row.human_label, int(row.target_id)) for row in conn.execute(
            text("SELECT human_label,target_id FROM ai_eval_scores"))}
    assert left == {("good", 40), (None, 5)}
