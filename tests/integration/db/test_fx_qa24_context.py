"""[TEST] 실제 정정 배정에 저장된 문안과 통신문의 연결을 확인해요."""
from sqlalchemy import text

from agents.guardrails.sensitive import mask_sensitive
from app.core import users
from app.mock import seed
from app.modules.orchestration import review_actions
from tests.integration.db.test_a_reply import test_correction_is_one_internal_review as make_correction


def test_saved_correction_has_original_document_and_preview(seeded_db):
    make_correction(seeded_db)
    with seeded_db.connect() as conn:
        saved = conn.execute(text("""
            SELECT r.id,r.payload,d.source_id,doc.title FROM agent_reviews r
            JOIN agent_dispatch d ON d.id=r.dispatch_id
            JOIN documents doc ON doc.id::text=d.source_id AND doc.org_id=d.org_id
            WHERE d.work_type='correction'
        """)).mappings().one()
    item, = review_actions.listing(users.get_user(seed.TEACHER), None, None, 1, 20)["items"]
    assert item["id"] == saved["id"]
    assert str(item["event_check"]["document_id"]) == saved["source_id"]
    assert item["event_check"]["document_title"] == mask_sensitive(saved["title"])
    assert item["request_preview"] == mask_sensitive(saved["payload"]["text"].split("\n")[0])[:40]
