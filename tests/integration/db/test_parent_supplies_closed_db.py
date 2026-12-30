"""[TEST] DB 달력 기준 방학·미확정 휴원·엇갈린 휴원의 준비물 조회를 검증해요."""

from datetime import date
from uuid import uuid4

from sqlalchemy import text

from app.core import parent_ask
from app.core.auth import issue_token
from app.core.users import get_user
from app.mock import seed
from app.modules.daily_notes import parent_supplies as service


def _insert_doc(conn, title, *, effective_from, content):
    doc = uuid4()
    conn.execute(
        text(
            """INSERT INTO documents (id,org_id,title,doc_type,visibility,source,effective_from,status,ingest_status,content_sha256)
               VALUES (:doc,:org,:title,'notice','parents','uploaded',:first,'active','succeeded',:sha)"""
        ),
        dict(doc=doc, org=seed.ORG, title=title, first=effective_from, sha=str(doc)),
    )
    conn.execute(
        text("INSERT INTO document_chunks (org_id,document_id,chunk_index,content) VALUES (:org,:doc,0,:content)"),
        dict(org=seed.ORG, doc=doc, content=content),
    )
    return doc


def test_confirmed_winter_vacation_uses_next_school_day_materials(db_client, seeded_db, monkeypatch):
    """[TEST] 확정 겨울방학 중 12/31 조회는 다음 등원일(1/4) 자료로 준비물을 찾아요."""
    monkeypatch.setattr(parent_ask, "kst_today", lambda: date(2026, 12, 30))
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET status='superseded' WHERE org_id=:org"), dict(org=seed.ORG))
        doc_dec = _insert_doc(conn, "[TEST] 12월 겨울방학 안내", effective_from="2026-12-01", content="겨울방학 12/24~1/3")
        _insert_doc(conn, "[TEST] 1월 개학 안내", effective_from="2027-01-01", content="1/4 개학 준비물: 물통·실내화")
        conn.execute(
            text(
                """INSERT INTO org_events (org_id,document_id,title,date,end_date,closed,kind,status,occasion,evidence,confirmed_by,confirmed_at)
                   VALUES (:org,:doc,'겨울방학','2026-12-24','2027-01-03',true,'period','confirmed',:occ,'{}'::jsonb,:user,now())"""
            ),
            dict(org=seed.ORG, doc=doc_dec, occ=uuid4(), user=seed.DIRECTOR),
        )
    seen = []

    def select(material, about):
        seen.append(material)
        return [dict(document_id=d["document_id"], document_title=d["title"], lines=["1/4 개학 준비물: 물통·실내화"])
                for d in material["documents"] if "1월 개학 안내" in d["title"]]

    monkeypatch.setattr(service, "lines_for", select)
    headers = {"Authorization": f"Bearer {issue_token(get_user(seed.PARENT))}"}
    resp = db_client.get(f"/api/v1/children/{seed.CHILD}/supplies?date=2026-12-31", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["closed"] is True
    assert body["closed_name"] == "겨울방학"
    assert body["next_school_day"] == "2027-01-04"
    assert body["items"] == [dict(document_title="[TEST] 1월 개학 안내", lines=["1/4 개학 준비물: 물통·실내화"])]
    assert len(seen) == 1 and seen[0]["day"] == "2027-01-04"


def test_pending_closure_reports_checking_without_assuming_closed(db_client, seeded_db, monkeypatch):
    """[TEST] 확인 전(pending) 휴원일은 쉬는 날로 단정하지 않고 checking=True로 내려줘요."""
    monkeypatch.setattr(parent_ask, "kst_today", lambda: date(2026, 12, 30))
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET status='superseded' WHERE org_id=:org"), dict(org=seed.ORG))
        doc = _insert_doc(conn, "[TEST] 휴원 검토 안내", effective_from="2027-01-01", content="1/5 임시 휴원 예정")
        conn.execute(
            text(
                """INSERT INTO org_events (org_id,document_id,title,date,end_date,closed,kind,status,occasion,evidence,confirmed_by,confirmed_at)
                   VALUES (:org,:doc,'임시 휴원','2027-01-05',NULL,true,'period','pending',:occ,'{}'::jsonb,NULL,NULL)"""
            ),
            dict(org=seed.ORG, doc=doc, occ=uuid4()),
        )
    monkeypatch.setattr(service, "lines_for", lambda material, about: [])
    headers = {"Authorization": f"Bearer {issue_token(get_user(seed.PARENT))}"}
    resp = db_client.get(f"/api/v1/children/{seed.CHILD}/supplies?date=2027-01-05", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("closed", False) is False
    assert body["checking"] is True
    assert body.get("next_school_day") is None
