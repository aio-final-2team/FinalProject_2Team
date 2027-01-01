"""[TEST] M137 검토 지적(6번) 회귀·재현 시험."""

from uuid import uuid4

from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_cards import BASE, auth

ORG = seed.ORG


def _insert_doc_chunk(conn, *, title, doc_type="notice", visibility="all", source="uploaded", content="[TEST] 내용"):
    doc = conn.scalar(text("""
        INSERT INTO documents (org_id,title,doc_type,visibility,source,status,ingest_status,content_sha256,is_virtual)
        VALUES (:org,:title,:doc_type,:visibility,:source,'active','succeeded',:sha,false) RETURNING id
    """), dict(org=ORG, title=title, doc_type=doc_type, visibility=visibility, source=source, sha=uuid4().hex))
    chunk = conn.scalar(text("""
        INSERT INTO document_chunks (document_id,org_id,chunk_index,location,content)
        VALUES (:doc,:org,0,'1쪽',:content) RETURNING id
    """), dict(doc=doc, org=ORG, content=content))
    return chunk


def test_edit_approve_preserves_staff_only_evidence(db_client, seeded_db):
    """[TEST] 6번: 공개 근거 일부(또는 전부)를 빼고 보내도 교직원 전용(visibility='staff') 근거 기록은 지우지 않는다."""
    rid, (cid,), _ = prepare(seeded_db, "inquiry")
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM card_evidence WHERE org_id=:org AND card_id=:cid"), dict(org=ORG, cid=cid))
        pub_a = _insert_doc_chunk(conn, title="[TEST] 공개 안내 A", visibility="all")
        pub_b = _insert_doc_chunk(conn, title="[TEST] 공개 안내 B", visibility="parents")
        staff_s = _insert_doc_chunk(conn, title="[TEST] 교직원 내부 지침", visibility="staff")
        for rank, chunk_id in enumerate((pub_a, pub_b, staff_s), 1):
            conn.execute(text("""
                INSERT INTO card_evidence(org_id, card_id, rank, chunk_id, quote, score)
                VALUES (:org, :cid, :rank, :chunk, :quote, 1.0)
            """), dict(org=ORG, cid=cid, rank=rank, chunk=chunk_id, quote=f"[TEST] 근거 {rank}"))

    # 담임은 공개 근거 B를 빼고 A만 남긴다(프론트는 staff_s를 보내지 않음).
    res = decide(
        db_client, cid, "edit_approve",
        edited_content={"text": "[TEST] A만 참고해 답장해요", "evidence_chunk_ids": [pub_a]},
    )
    assert res.status_code == 200, res.text

    # 보호자에게는 공개 근거 A만 보인다.
    parent_sources = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()["sources"]
    assert len(parent_sources) == 1

    # DB card_evidence와 교직원 상세에는 A와 staff_s가 모두 살아 있어야 한다(B만 제거).
    with seeded_db.connect() as conn:
        kept = conn.scalars(text(
            "SELECT chunk_id FROM card_evidence WHERE org_id=:org AND card_id=:cid ORDER BY rank"
        ), dict(org=ORG, cid=cid)).all()
    assert kept == [pub_a, staff_s]
    staff_ev = db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER)).json()["evidence"]
    assert [e["chunk_id"] for e in staff_ev] == [pub_a, staff_s]

    # 공개 근거를 전부 빼고 보내도(evidence_chunk_ids: []) staff 근거는 보존돼야 한다.
    rid2, (cid2,), _ = prepare(seeded_db, "inquiry")
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM card_evidence WHERE org_id=:org AND card_id=:cid"), dict(org=ORG, cid=cid2))
        pub_c = _insert_doc_chunk(conn, title="[TEST] 공개 안내 C", visibility="all")
        staff_s2 = _insert_doc_chunk(conn, title="[TEST] 교직원 내부 지침 2", visibility="staff")
        for rank, chunk_id in enumerate((pub_c, staff_s2), 1):
            conn.execute(text("""
                INSERT INTO card_evidence(org_id, card_id, rank, chunk_id, quote, score)
                VALUES (:org, :cid, :rank, :chunk, :quote, 1.0)
            """), dict(org=ORG, cid=cid2, rank=rank, chunk=chunk_id, quote=f"[TEST] 근거 {rank}"))

    res2 = decide(
        db_client, cid2, "edit_approve",
        edited_content={"text": "[TEST] 근거 없이 직접 답장해요", "evidence_chunk_ids": []},
    )
    assert res2.status_code == 200, res2.text
    assert db_client.get(f"{BASE}/requests/{rid2}", headers=auth(seed.PARENT)).json()["sources"] == []
    with seeded_db.connect() as conn:
        kept2 = conn.scalars(text(
            "SELECT chunk_id FROM card_evidence WHERE org_id=:org AND card_id=:cid ORDER BY rank"
        ), dict(org=ORG, cid=cid2)).all()
    assert kept2 == [staff_s2]


def test_public_api_law_parent_visible_matches_citation_rule(db_client, seeded_db):
    """[TEST] 6번: 공공 API 법령 근거는 초안에 법령 첫 낱말이 적혀 있을 때만 parent_visible=True로 내려간다."""
    _, (cid,), _ = prepare(seeded_db, "inquiry")
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM card_evidence WHERE org_id=:org AND card_id=:cid"), dict(org=ORG, cid=cid))
        law_uncited = _insert_doc_chunk(conn, title="유아교육법 제10조", doc_type="law", visibility="all", source="public_api")
        law_cited = _insert_doc_chunk(conn, title="아동복지법 제17조", doc_type="law", visibility="all", source="public_api")
        conn.execute(text("""
            UPDATE cards SET draft=jsonb_build_object('text', '[TEST] 아동복지법 기준을 안내드려요.') WHERE id=:cid
        """), dict(cid=cid))
        for rank, chunk_id in enumerate((law_uncited, law_cited), 1):
            conn.execute(text("""
                INSERT INTO card_evidence(org_id, card_id, rank, chunk_id, quote, score)
                VALUES (:org, :cid, :rank, :chunk, '조문', 1.0)
            """), dict(org=ORG, cid=cid, rank=rank, chunk=chunk_id))

    ev = {e["chunk_id"]: e["parent_visible"] for e in db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER)).json()["evidence"]}
    assert ev[law_uncited] is False
    assert ev[law_cited] is True


def test_edit_approve_same_text_evidence_only_preserves_partial(db_client, seeded_db):
    """[TEST] 6번: partial 문의에서 본문은 안 고치고 근거 칩만 빼도 partial 플래그가 유지돼 처리 완료가 가능하다."""
    rid, (cid,), _ = prepare(seeded_db, "inquiry")
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM card_evidence WHERE org_id=:org AND card_id=:cid"), dict(org=ORG, cid=cid))
        pub_a = _insert_doc_chunk(conn, title="[TEST] 공개 A", visibility="all")
        pub_b = _insert_doc_chunk(conn, title="[TEST] 공개 B", visibility="all")
        for rank, chunk_id in enumerate((pub_a, pub_b), 1):
            conn.execute(text("""
                INSERT INTO card_evidence(org_id, card_id, rank, chunk_id, quote, score)
                VALUES (:org, :cid, :rank, :chunk, :quote, 1.0)
            """), dict(org=ORG, cid=cid, rank=rank, chunk=chunk_id, quote=f"[TEST] 근거 {rank}"))
        conn.execute(text("""
            UPDATE cards SET draft=jsonb_build_object('text', '[TEST] 나머지는 확인한 뒤 알려 드릴게요.', 'partial', true)
            WHERE id=:cid
        """), dict(cid=cid))

    sent = decide(
        db_client, cid, "edit_approve", version=1,
        edited_content={"text": "[TEST] 나머지는 확인한 뒤 알려 드릴게요.", "evidence_chunk_ids": [pub_a]},
    )
    assert sent.status_code == 200, sent.text

    # partial이 유지돼 처리 완료(complete)가 가능해야 한다.
    done = decide(db_client, cid, "complete", version=2, reason_text="[TEST] 추가 안내 완료")
    assert done.status_code == 200, done.text
    assert done.json()["request"]["status"] == "completed"
