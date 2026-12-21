"""[TEST] 적용일과 관람일이 비어 있는 같은 공지를 A 배정부터 저장까지 대조한다."""

import json

import pytest
from sqlalchemy import text

from app.core.pii_fields import pii_text

from app.modules.documents import reply_service
from tests.integration.db.test_a_reply import run, start
from tests.integration.db.test_a_sources import EVENT, TODAY, upload
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_fx_fail_care_inquiry import lookup, stored

PENDING = "관람일은 대관 회신 뒤 정합니다."
KNOWN = "입장료는 0원입니다."


@pytest.mark.parametrize("question,stop", [
    ("관람일이 언제인가요?", True), ("입장료가 얼마인가요?", False), ("관람일은 정해졌나요?", False),
])
def test_same_notice_separates_missing_value_from_known_status(seeded_db, monkeypatch, question, stop):
    doc, _ = upload(f"{EVENT} {PENDING} {KNOWN}")
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET effective_from=NULL WHERE id=:id"), dict(id=doc["id"]))
        rid = start(conn, body=f"[TEST] {EVENT} {question}")

    seen = {}

    def respond(self, system, user):
        data = seen[self.role] = json.loads(user)
        if self.role == "CHECKER":
            return dict(passed=True, issues=[], answerable=not stop)
        chunk = next(c for c in data["chunks"] if PENDING in c["content"])
        quote = KNOWN if "입장료" in question else PENDING
        # '아직 정해지지 않음' 자체는 인용 가능해도 요청한 날짜를 얻지 못했다.
        return dict(text=quote, evidence=[dict(chunk_id=chunk["chunk_id"], quote=quote)],
                    no_evidence=False, answerable=not stop, teacher_note="관람일 확인이 필요해요." if stop else "")

    monkeypatch.setattr(reply_service._Model, "json", respond)
    result, = run(seeded_db, rid)
    assert [h.code for h in result.holds] == (["H3"] if stop else [])
    with seeded_db.connect() as conn:
        card = stored(conn, rid)
        assert card["check_result"]["passed"] is not stop
        assert card["draft"]["no_evidence"] is stop
        if stop:
            assert "확인" in card["draft"]["text"] and "관람일" in card["draft"]["teacher_note"]
        else:
            assert card["draft"]["text"] == (KNOWN if "입장료" in question else PENDING)
        assert conn.scalar(text("""
            SELECT count(*) FROM agent_holds h JOIN agent_dispatch d ON h.dispatch_id=d.id
            WHERE d.incident_id=:id AND h.code='H3' AND released_at IS NULL
        """), dict(id=rid)) == int(stop)
    for role in ("DOCUMENT", "CHECKER"):
        data = seen[role]
        chunk = next(c for c in data["chunks"] if PENDING in c["content"])
        assert chunk["chunk_id"] in data["source_context"]["undated_documents"]


def test_no_record_does_not_block_an_independent_fact(seeded_db, monkeypatch):
    upload(f"{EVENT} {KNOWN}")
    question = f"[TEST] 오늘 관찰 내용과 {EVENT} 입장료를 알려 주세요."
    with seeded_db.begin() as conn:
        rid = start(conn, body=question)

    seen = []

    def respond(self, system, user):
        data = json.loads(user)
        seen.append(data)
        if self.role == "CHECKER":
            return dict(passed=True, issues=[], answerable=True)
        doc = next(c for c in data["chunks"] if KNOWN in c["content"])
        evidence = [dict(chunk_id=doc["chunk_id"], quote=KNOWN)]
        return dict(text=KNOWN, evidence=evidence, answerable=True, no_evidence=True, partial=True,
                    facts=[dict(text=KNOWN, evidence=evidence)], unanswered=["오늘 관찰 내용"])

    monkeypatch.setattr(reply_service._Model, "json", respond)
    plan = [lookup("오늘 관찰 내용", "child_records", date=str(TODAY)),
            lookup(EVENT, "documents", doc_type="notice", query=EVENT)]
    result, = run(seeded_db, rid, Reader(dict(care_sources=plan)))
    assert len(seen) == 2 and not result.holds
    for data in seen:
        assert data["source_context"]["empty_reads"] == [{"tool": "child_records", "date": str(TODAY)}]
        assert all("tool" not in c for c in data["chunks"])
    with seeded_db.connect() as conn:
        card = stored(conn, rid)
        assert card["check_result"]["passed"]
        assert KNOWN in card["draft"]["text"] and "오늘 관찰 내용" in card["draft"]["text"]
        assert conn.scalar(pii_text("SELECT quote FROM card_evidence WHERE card_id=:id", reads=('card_evidence.quote',)), dict(id=card["id"])) == KNOWN
