"""배포로 DB가 바뀌고 새 API가 뜨는 동안, 켜 둔 옛 API가 그대로 답하고 저장해요(DEPLOY.md 5-11)."""
from sqlalchemy import text

from app.core.db import get_engine
from app.core.log_policy import write
from app.mock import seed
from db.seeds.fill import fill_existing


def test_open_connection_survives_a_new_column(seeded_db):
    with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as old_api:
        def read():
            return len(old_api.execute(text("SELECT * FROM notifications LIMIT 1")).keys())
        before = [read() for _ in range(8)]  # 같은 조회를 되풀이하면 연결이 조회 계획을 외울 수 있어요
        with seeded_db.begin() as migration:
            migration.execute(text("ALTER TABLE notifications ADD COLUMN rolling_test int"))
        try:
            assert read() == before[0] + 1
        finally:
            with seeded_db.begin() as migration:
                migration.execute(text("ALTER TABLE notifications DROP COLUMN rolling_test"))


def test_access_log_is_saved_while_the_new_api_fills_seeds(seeded_db):
    with seeded_db.begin() as filling:
        fill_existing(filling)
        assert write("INSERT INTO access_logs(org_id,user_id,role,action,resource_type,resource_id,result) "
                     "VALUES (:org,:user,'teacher','read','child',:user,'allowed') RETURNING id", {"org": seed.ORG, "user": seed.TEACHER})
