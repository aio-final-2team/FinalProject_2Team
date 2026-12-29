"""[TEST] 선택·확인 변경의 정정은 노출된 값만 공유하고 날짜 장부와 함께 남는다."""
import pytest
from sqlalchemy import text
from app.mock import seed
from tests.integration.db.test_event_book import upload, confirm
from tests.integration.db.test_event_book import reader as reader
from tests.integration.db.test_doc_compare import choose, show
from tests.integration.db.test_pr2fix_int import design_a as design_a


def corrections(db):
    with db.connect() as conn:
        return conn.execute(text("SELECT source_id,classroom_id FROM agent_dispatch WHERE work_type='correction' ORDER BY classroom_id")).all()


@pytest.mark.parametrize("visibility,confirmed,count", [("staff",False,0),("staff",True,1),("all",False,1)])
def test_choice_enqueues_only_exposed_losing_values(db_client, seeded_db, visibility, confirmed, count):
    rooms = [seed.CLASS_STAR]
    old = upload(db_client, "- 재롱잔치: 2032-12-17", rooms=rooms, visibility=visibility)
    if confirmed:
        assert confirm(db_client, old, "재롱잔치", "2032-12-17").status_code == 201
    new = upload(db_client, "- 재롱잔치: 2032-12-18", rooms=rooms)
    check, = show(db_client, new)["conflicts"]
    assert choose(db_client, new, check["id"], "new").status_code == 200
    assert len(corrections(seeded_db)) == count


def test_confirm_changed_date_records_choice_on_event_read_and_deduplicates(db_client, seeded_db):
    old = upload(db_client, "- 재롱잔치: 2032-12-17", rooms=[seed.CLASS_STAR])
    assert confirm(db_client, old, "재롱잔치", "2032-12-17").status_code == 201
    new = upload(db_client, "- 재롱잔치: 2032-12-18", rooms=[seed.CLASS_STAR], replaces_document_id=old)
    before = next(r["before"] for r in show(db_client, new)["event_review"]["rows"] if r["before"])
    for _ in range(2):
        assert confirm(db_client, new, "재롱잔치", "2032-12-18", replaces=before).status_code == 201
    assert len(corrections(seeded_db)) == 1
    with seeded_db.connect() as conn:
        row, = conn.execute(text("SELECT c.choice,d.source_kind,c.facts FROM event_checks c JOIN agent_dispatch d ON d.id=c.dispatch_id"))
        assert row[:2] == ("new", "event_read")
        assert [f["value"] for f in row.facts] == ["2032-12-17", "2032-12-18"]
