"""[TEST] 틀린 요일·날짜는 해당 일정만 확인하고 이미 물은 자료는 중복시키지 않는다."""
from sqlalchemy import text
from app.mock import seed
from app.modules.orchestration import entry
from tests.integration.db.test_event_book import upload, lines, listed
from tests.integration.db.test_event_book import reader as reader
from tests.integration.db.test_doc_compare import show
from tests.integration.db.test_pr2fix_int import design_a as design_a


def test_invalid_occurrence_waits_while_valid_one_survives(db_client, seeded_db):
    doc = upload(db_client, "- 숲체험: 2032-12-23", "- 숲체험: 2032-12-24(목)", rooms=[seed.CLASS_STAR])
    rows = show(db_client, doc)["event_review"]["rows"]
    assert sorted(r["status"] for r in rows) == ["pending", "unread"]
    assert [r["date"] for r in listed(db_client)["items"]] == ["2032-12-23"]
    entry.sweep(entry.datetime.now(entry.KST), "api")
    assert show(db_client, doc)["event_review"]["rows"] == rows
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM notifications WHERE dedupe_key LIKE 'event_read:%'")) == 1
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE purpose='correction'"))


def test_wrong_weekday_is_a_question_before_any_correction(db_client, seeded_db):
    doc = upload(db_client, "- 겨울공연: 2032-12-24(목)", rooms=[seed.CLASS_STAR], display_title="[TEST] 공연 안내")
    row, = show(db_client, doc)["event_review"]["rows"]
    assert row["status"] == "unread" and listed(db_client)["items"] == []
    assert upload(db_client, "- 겨울공연: 2032-12-24(목)", rooms=[seed.CLASS_STAR], display_title="[TEST] 공연 안내", expected=200) == doc
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM notifications WHERE dedupe_key LIKE 'event_read:%'")) == 1
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE purpose='correction'"))
