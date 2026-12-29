"""[TEST] 카드 없는 검토도 맡은 글 구간과 행사 충돌을 보여줘요."""
import json

import pytest

from sqlalchemy import text

from agents.guardrails.sensitive import mask_sensitive
from app.mock import seed
from app.modules.requests import events
from tests.integration.api.test_a_review_api import URL, prepare, request_source
from tests.integration.db.test_cards import auth


def test_request_context_uses_masked_assigned_span(db_client, seeded_db):
    source = request_source("db")
    review = prepare("consultation", "consult_slots", source=source)
    body = "[TEST] 문의 앞부분\n상담 희망 010-1234-5678 " + "긴 내용" * 20 + "\n비공개 다음 줄"
    start = body.index("상담")
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE requests SET body=:body WHERE id=:id"), dict(body=body, id=source))
        conn.execute(text("UPDATE request_messages SET body=:body WHERE request_id=:id"), dict(body=body, id=source))
        conn.execute(text("""UPDATE agent_dispatch SET evidence_start=:start,evidence_end=:end
                             WHERE id=(SELECT dispatch_id FROM agent_reviews WHERE id=:id)"""),
                     dict(start=start, end=len(body), id=review))
        child = conn.scalar(text("SELECT display_name FROM children WHERE id=:id"), dict(id=seed.CHILD))
    item, = db_client.get(URL, headers=auth(seed.TEACHER)).json()["items"]
    assert item["child_name"] == child
    # 첫 줄 전체를 가린 뒤 40자로 자른다(자른 번호 조각이 가림을 비켜 가지 않게).
    assert item["request_preview"] == mask_sensitive(body[start:].split("\n")[0])[:40]
    assert "010-1234-5678" not in str(item) and "비공개 다음 줄" not in str(item)


@pytest.mark.parametrize("shared", [False, True])
def test_event_report_has_document_and_saved_conflict(db_client, seeded_db, shared):
    review = prepare("event_check", "director_report")
    conflicts = [{"kind": "weekday", "date": "2026-12-25", "written": "목", "weekday": "금"},
                 {"kind": "date", "dates": ["2026-12-25", "2026-12-26"], "ids": [1, 2]}]
    with seeded_db.begin() as conn:
        doc = conn.execute(text("SELECT id,title FROM documents WHERE org_id=:org ORDER BY id LIMIT 1"),
                           dict(org=seed.ORG)).one()
        key = conn.scalar(text("SELECT dispatch_id FROM agent_reviews WHERE id=:id"), dict(id=review))
        conn.execute(text("UPDATE agent_dispatch SET source_id=:doc WHERE id=:id"), dict(doc=str(doc.id), id=key))
        owner = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=(SELECT incident_id FROM agent_dispatch WHERE id=:id) AND seq IS NULL"), dict(id=key)) if shared else key
        check = conn.scalar(text("""INSERT INTO event_checks(org_id,classroom_id,event_key,dispatch_id,facts,conflicts,source_version)
                            VALUES (:org,:room,'[TEST] 행사',:key,'[]',CAST(:conflicts AS jsonb),1) RETURNING id"""),
                     dict(org=seed.ORG, room=seed.CLASS_STAR, key=owner, conflicts=json.dumps(conflicts)))
        if shared:
            events.record(conn, dict(org_id=seed.ORG, id=None), "checked", dispatch_id=str(key), shared_check=str(check))
    item, = db_client.get(URL, headers=auth(seed.DIRECTOR)).json()["items"]
    assert item["event_check"]["document_id"] == str(doc.id)
    assert item["event_check"]["document_title"] == doc.title
    assert item["event_check"]["conflicts"] == conflicts
