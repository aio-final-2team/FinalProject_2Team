"""[TEST] 반마다 점검하던 대신 자료 한 번의 읽기로 여러 일정을 보존하고 다시 올려도 중복시키지 않는다."""
from sqlalchemy import text
from app.mock import seed
from app.modules.orchestration import entry
from tests.integration.db.test_event_book import upload, lines
from tests.integration.db.test_event_book import reader as reader
from tests.integration.db.test_pr2fix_int import design_a as design_a


def test_each_event_is_kept_once_per_document_after_replay(db_client, seeded_db):
    body = "- 별빛체험: 2032-12-23\n- 하늘체험: 2032-12-24(목)"
    doc = upload(db_client, body, rooms=[seed.CLASS_STAR])
    before = lines(db_client, doc)
    assert sorted((name,status) for name,_,status in before) == [("별빛체험","pending"),("하늘체험","unread")]
    assert upload(db_client, body, rooms=[seed.CLASS_STAR], expected=200) == doc
    entry.sweep(entry.datetime.now(entry.KST), "api")
    assert lines(db_client, doc) == before
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE source_kind='event_read' AND source_id=:doc"),dict(doc=doc)) == 1
        assert conn.scalar(text("SELECT count(*) FROM notifications WHERE dedupe_key LIKE 'event_read:%'")) == 1
