"""[TEST] 자료를 맞춰 본 선점이 닫힌 뒤, 사람이 고른 정정은 별도 선점으로 한 번만 처리한다."""

from sqlalchemy import text

from app.core import db
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.documents import reply_service
from app.modules.orchestration import entry
from tests.integration.db.test_doc_compare import choose, show
from tests.integration.db.test_event_book import reader as reader, upload
from tests.integration.db.test_pr2fix_int import design_a as design_a


def test_chosen_document_assigns_correction_with_its_own_claim(db_client, seeded_db, reader, monkeypatch):
    old = upload(db_client, "- 재롱잔치: 2032-12-17", rooms=[seed.CLASS_STAR])
    new = upload(db_client, "- 재롱잔치: 2032-12-18", rooms=[seed.CLASS_STAR])
    check, = show(db_client, new)["conflicts"]
    with seeded_db.connect() as conn:
        assert conn.execute(text("""SELECT status,lease_until FROM agent_dispatch
            WHERE org_id=:org AND source_kind='doc_compare' AND source_id=:doc"""),
            dict(org=seed.ORG, doc=new)).one() == ("done", None)
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE work_type='correction'"))
    assert choose(db_client, new, check["id"], "new").status_code == 200
    with seeded_db.connect() as conn:
        job = conn.scalar(text("SELECT id FROM agent_dispatch WHERE work_type='correction'"))
        assert job is not None
    calls = []

    def correct(**data):
        assert not db.holding()
        calls.append(data)
        return reply_service.correction_fallback(**{k: data[k] for k in ("name", "before", "after")})

    monkeypatch.setattr(reply_service, "correction_text", correct)
    entry.run_dispatch(job)
    entry.run_dispatch(job)
    with seeded_db.connect() as conn:
        row = conn.execute(text("SELECT work_type,source_kind,status,attempt,lease_until FROM agent_dispatch WHERE id=:id"),
                           dict(id=job)).one()
        assert tuple(row) == ("correction", "event_check", "done", 1, None)
        review, = cards.reviews(conn, seed.ORG, job)
        assert (review["kind"], review["purpose"]) == ("reply_draft", "correction")
        assert "17" in review["payload"]["text"] and "18" in review["payload"]["text"]
        assert not conn.scalar(text("SELECT count(*) FROM agent_holds WHERE dispatch_id=:id"), dict(id=job))
    assert len(calls) == 1 and old != new
