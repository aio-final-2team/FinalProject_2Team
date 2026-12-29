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
        assert [f["value"] for f in row.facts] == ["12월 17일(금)", "12월 18일(토)"]


@pytest.mark.parametrize("failures,status,kept", [(None,"done",True),(["date"],"open",True),(["date"],"failed",True),
    (["date"],"done",False),(["date","meal"],"done",True),(["date","legend"],"done",True),(["other"],"done",True)])
def test_only_date_only_marker_after_finished_event_read_is_hidden(db_client, seeded_db, failures, status, kept):
    import json
    from datetime import date
    from app.modules.documents import menu_book, menu_check, menu_jobs
    doc = upload(db_client, "- 숲놀이: 2032-12-23")
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM menu_book WHERE document_id=:doc"), dict(doc=doc))
        menu_jobs.insert(conn, seed.ORG, doc, [menu_check.marker("unread", "[TEST] 같은 까닭", **({"failures":failures} if failures else {}))])
        conn.execute(text("UPDATE agent_dispatch SET status=:status WHERE source_kind='event_read' AND source_id=:doc"), dict(doc=doc,status=status))
        assert any(str(r["id"]) == doc for r in menu_book.overview(conn, seed.ORG, date(2032,12,7))["documents"]) is kept


@pytest.mark.parametrize("first,last,closed,new_first,new_last,new_closed,expected", [
    ("2027-01-13",None,False,"2027-01-14",None,False,["1월 13일(수)", "1월 14일(목)"]),
    ("2027-01-13","2027-01-15",True,"2027-01-14","2027-01-16",True,
     ["1월 13일(수) ~ 1월 15일(금) 휴원", "1월 14일(목) ~ 1월 16일(토) 휴원"]),
    ("2026-12-31",None,False,"2027-01-14",None,False,["2026년 12월 31일(목)", "2027년 1월 14일(목)"]),
    ("2027-01-14",None,False,"2027-01-14",None,True,["1월 14일(목) 정상 운영", "1월 14일(목) 휴원"]),
    ("2027-01-14",None,True,"2027-01-14",None,False,["1월 14일(목) 휴원", "1월 14일(목) 정상 운영"]),
], ids=["date", "period", "year", "close", "open"])
def test_changed_calendar_values_are_readable_and_retry_is_one_correction(
        db_client, seeded_db, first, last, closed, new_first, new_last, new_closed, expected):
    doc = upload(db_client, "[TEST] 원 운영 안내", effective_from="2026-12-01")
    previous = confirm(db_client, doc, "원 운영", first, end_date=last, closed=closed)
    assert previous.status_code == 201, previous.text
    before = dict(event_id=previous.json()["event_id"], date=first, end_date=last, closed=closed)
    for _ in range(2):
        changed = confirm(db_client, doc, "원 운영", new_first, end_date=new_last, closed=new_closed, replaces=before)
        assert changed.status_code == 201, changed.text
    with seeded_db.connect() as conn:
        facts, = conn.scalars(text("SELECT facts FROM event_checks"))
        assert [f["value"] for f in facts] == expected
        assert [f["quote"] for f in facts] == expected
        assert [f["days"] for f in facts] == [[first], [new_first]]
        assert [f["key"] for f in facts] == [
            first + (" ~ " + last if last else "") + (" 휴원" if closed else ""),
            new_first + (" ~ " + new_last if new_last else "") + (" 휴원" if new_closed else "")]
    assert len(corrections(seeded_db)) == 2  # 원 전체: 담임 두 명에게 각 한 건, 재시도는 추가하지 않는다.
