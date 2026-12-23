"""[TEST] 정정 검토는 저장된 초안 요지와 같은 기관의 통신문을 보여줘요."""
import json

from sqlalchemy import text

from agents.guardrails.sensitive import mask_sensitive
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.test_a_review_api import URL, mode as mode, prepare

# 화면은 외부 요청 없이 모의 API 응답을 연결하고 headless Chromium으로 확인해요.
from tests.integration.api.test_mt_rvw_inbox import review, scene as scene
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web


def test_correction_context_masks_before_truncating(client, teacher, mode):
    rid = prepare("correction", "reply_draft")
    body = "[TEST] 정정 " + "긴" * 22 + " 010-1234-5678 내용" * 6 + "\n비공개 다음 줄"
    if mode == "mock":
        doc = next(iter(store.state().documents.values()))
        row = store.state().agent_reviews[rid]
        row.update(source_kind="event_check", source_id=str(doc.id), payload=dict(text=body))
        doc_id, title = doc.id, doc.title
    else:
        with transaction() as conn:
            doc_id, title = conn.execute(text("SELECT id,title FROM documents WHERE org_id=:org LIMIT 1"),
                                         dict(org=seed.ORG)).one()
            conn.execute(text("UPDATE agent_reviews SET payload=CAST(:p AS jsonb) WHERE id=:id"),
                         dict(id=rid, p=json.dumps(dict(text=body))))
            conn.execute(text("""UPDATE agent_dispatch SET source_kind='event_check',source_id=:doc
                                 WHERE id=(SELECT dispatch_id FROM agent_reviews WHERE id=:id)"""),
                         dict(doc=str(doc_id), id=rid))
    item, = client.get(URL, headers=teacher).json()["items"]
    assert item["event_check"] == dict(document_id=str(doc_id), document_title=mask_sensitive(title), conflicts=[])
    assert item["request_preview"] == mask_sensitive(body.split("\n")[0])[:40]
    assert len(item["request_preview"]) == 40
    assert "010-1234-5678" not in str(item) and "비공개 다음 줄" not in item["request_preview"]




def test_correction_screen_shows_document_and_preview(scene):
    page, start, reviews, *_ = scene
    row = review(card=None, reason="검토해 주세요")
    row.update(kind="reply_draft", request_preview="[TEST] 행사 날짜를 바로잡아요",
               event_check=dict(document_id="test-document", document_title="겨울 행사 통신문", conflicts=[]))
    row["target"].update(work_type="correction", source_kind="event_check")
    reviews.append(row)
    start("director")
    detail = page.get_by_role("article")
    assert detail.get_by_role("heading").inner_text() == "[TEST] 행사 날짜를 바로잡아요 — 겨울 행사 통신문"
    assert detail.get_by_text("통신문 ID: test-document", exact=True).is_visible()
    assert detail.get_by_role("link", name="원 자료에서 확인하기").get_attribute("href") == "/director/overview"
