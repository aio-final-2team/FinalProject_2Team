"""[TEST] QA 원을 초기화하면 해당 원의 기록만 지워진다."""

from sqlalchemy import text

from app.core.qa_orgs import qa_id
from app.mock import seed
from tests.integration.api.test_qa_sandbox import RESET, login, qa_db as qa_db
from tests.integration.db.test_mt_base_records import PRIVATE, TABLES, add_rows


def test_reset_scoped_logs(client, qa_db, seeded_db):
    headers = login(client)
    own, neighbor = [qa_id(tag, seed.ORG) for tag in ("sj", "ym")]
    with seeded_db.begin() as c:
        for org in (own, neighbor):
            child, note = c.execute(text("SELECT child_id,id FROM daily_notes WHERE org_id=:org LIMIT 1"),
                                    dict(org=org)).one()
            add_rows(c, org, child, note)

    response = client.post(RESET, headers=headers)
    assert response.status_code == 200 and PRIVATE not in response.text
    with seeded_db.connect() as c:
        for table in TABLES:
            assert response.json()["deleted"][table] >= 1
            assert c.execute(text(f"SELECT org_id FROM {table} WHERE org_id IN (:own,:other)"),
                             dict(own=own, other=neighbor)).all() == [(neighbor,)]
