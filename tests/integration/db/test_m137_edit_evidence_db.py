"""[TEST] M137(db): 수정 답장 발송 시 evidence_chunk_ids로 card_evidence를 정리하고 보호자 출처를 맞춘다."""

import pytest
from sqlalchemy import text

from app.mock import seed
from tests.integration.api.helpers import err
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_cards import BASE, auth

ORG = seed.ORG


def _attach_two_public_chunks(engine, cid):
    with engine.begin() as conn:
        rows = conn.execute(text("""
            SELECT ch.id FROM document_chunks ch
            JOIN documents d ON (d.id, d.org_id)=(ch.document_id, ch.org_id)
            WHERE ch.org_id=:org AND d.visibility IN ('parents','all') AND d.status='active'
            ORDER BY ch.id LIMIT 2
        """), dict(org=ORG)).scalars().all()
        assert len(rows) == 2
        conn.execute(text("DELETE FROM card_evidence WHERE org_id=:org AND card_id=:cid"), dict(org=ORG, cid=cid))
        for rank, chunk_id in enumerate(rows, 1):
            conn.execute(text("""
                INSERT INTO card_evidence(org_id, card_id, rank, chunk_id, quote, score)
                VALUES (:org, :cid, :rank, :chunk, :quote, 1.0)
            """), dict(org=ORG, cid=cid, rank=rank, chunk=chunk_id, quote=f"[TEST] 근거 {rank}"))
        return rows[0], rows[1]


def test_db_card_detail_includes_chunk_id_and_parent_visible(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, "inquiry")
    chunk_a, chunk_b = _attach_two_public_chunks(seeded_db, cid)
    detail = db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER))
    assert detail.status_code == 200, detail.text
    ev = detail.json()["evidence"]
    assert [e["chunk_id"] for e in ev] == [chunk_a, chunk_b]
    assert all(e["parent_visible"] is True for e in ev)


def test_db_edit_approve_drop_all_evidence(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, "inquiry")
    _attach_two_public_chunks(seeded_db, cid)
    res = decide(
        db_client, cid, "edit_approve",
        edited_content={"text": "[TEST] 보라색 장갑을 찾았어요", "evidence_chunk_ids": []},
    )
    assert res.status_code == 200, res.text
    parent_detail = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert parent_detail["sources"] == []
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM card_evidence WHERE card_id=:cid"), dict(cid=cid)) == 0


def test_db_edit_approve_keep_subset_evidence(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, "inquiry")
    chunk_a, _ = _attach_two_public_chunks(seeded_db, cid)
    res = decide(
        db_client, cid, "edit_approve",
        edited_content={"text": "[TEST] 첫째 규정만 참고", "evidence_chunk_ids": [chunk_a]},
    )
    assert res.status_code == 200, res.text
    parent_detail = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert len(parent_detail["sources"]) == 1
    assert set(parent_detail["sources"][0]) == {"document_title", "location", "effective_from"}
    with seeded_db.connect() as conn:
        kept = conn.scalars(text("SELECT chunk_id FROM card_evidence WHERE card_id=:cid"), dict(cid=cid)).all()
        assert kept == [chunk_a]


def test_db_edit_approve_without_key_keeps_all(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, "inquiry")
    _attach_two_public_chunks(seeded_db, cid)
    res = decide(
        db_client, cid, "edit_approve",
        edited_content={"text": "[TEST] 말투만 다듬음"},
    )
    assert res.status_code == 200, res.text
    parent_detail = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert len(parent_detail["sources"]) == 2


@pytest.mark.parametrize("bad_ids", [[999999], "not-a-list", ["1"], [True]])
def test_db_edit_approve_rejects_invalid_chunk_ids(db_client, seeded_db, bad_ids):
    rid, (cid,), _ = prepare(seeded_db, "inquiry")
    _attach_two_public_chunks(seeded_db, cid)
    res = decide(
        db_client, cid, "edit_approve",
        edited_content={"text": "[TEST] 답장", "evidence_chunk_ids": bad_ids},
    )
    err(res, 422, "VALIDATION_FAILED")


def test_db_edit_approve_same_text_drop_evidence_only(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, "inquiry")
    chunk_a, _ = _attach_two_public_chunks(seeded_db, cid)
    orig = db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER)).json()["card"]["draft"]["text"]
    res = decide(
        db_client, cid, "edit_approve",
        edited_content={"text": orig, "evidence_chunk_ids": [chunk_a]},
    )
    assert res.status_code == 200, res.text
    parent_detail = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert len(parent_detail["sources"]) == 1
