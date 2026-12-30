"""[TEST] DB 달력 기준 방학·미확정 휴원·엇갈린 휴원의 준비물 조회를 검증해요."""

from datetime import date
from uuid import uuid4

from sqlalchemy import text

from app.core import parent_ask
from app.core.auth import issue_token
from app.core.users import get_user
from app.mock import seed
from app.modules.daily_notes import parent_supplies as service


def _insert_doc(conn, title, *, effective_from, effective_to=None, content, visibility="parents"):
    doc = uuid4()
    conn.execute(
        text(
            """INSERT INTO documents (id,org_id,title,doc_type,visibility,source,effective_from,effective_to,status,ingest_status,content_sha256)
               VALUES (:doc,:org,:title,'notice',:vis,'uploaded',:first,:last,'active','succeeded',:sha)"""
        ),
        dict(doc=doc, org=seed.ORG, title=title, vis=visibility, first=effective_from, last=effective_to, sha=str(doc)),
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


def test_disputed_chunkless_vacation_unifies_calendar_and_supplies_and_ignores_stale_pending(db_client, seeded_db, monkeypatch):
    """[TEST] #9 DB: chunk/line 없는 확정 방학이 엇갈리면 원 달력과 준비물 모두 확인 중으로 보고, 이미 확정한 행사의 옛 pending 줄은 무시해요."""
    import json
    from app.modules.documents import compare_jobs

    monkeypatch.setattr(parent_ask, "kst_today", lambda: date(2026, 12, 30))
    monkeypatch.setattr(compare_jobs, "today", lambda: date(2026, 12, 30))
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET status='superseded' WHERE org_id=:org"), dict(org=seed.ORG))
        doc_old = _insert_doc(conn, "[TEST] 12월 겨울방학 안내", effective_from="2026-12-01", content="겨울방학 12/24~1/3")
        doc_new = _insert_doc(conn, "[TEST] 1월 일정표", effective_from="2026-12-15", content="겨울방학 12/26~1/3")
        occ_vac = uuid4()
        conn.execute(
            text(
                """INSERT INTO org_events (org_id,document_id,title,date,end_date,closed,kind,status,occasion,evidence,confirmed_by,confirmed_at)
                   VALUES (:org,:doc,'겨울방학','2026-12-24','2027-01-03',true,'period','confirmed',:occ,'{}'::jsonb,:user,now())"""
            ),
            dict(org=seed.ORG, doc=doc_old, occ=occ_vac, user=seed.DIRECTOR),
        )
        conn.execute(
            text(
                """INSERT INTO org_events (org_id,document_id,title,date,end_date,closed,kind,status,occasion,evidence,confirmed_by,confirmed_at)
                   VALUES (:org,:doc,'겨울방학','2026-12-26','2027-01-03',true,'period','pending',:occ,CAST(:ev AS jsonb),NULL,NULL)"""
            ),
            dict(org=seed.ORG, doc=doc_new, occ=occ_vac, ev=json.dumps({"chunk": 0, "line": 0})),
        )
        from app.modules.consultations import ports as check_ports
        from app.modules.orchestration import store as orch_store
        disp = orch_store.enqueue_document(conn, seed.ORG, doc_new, "doc_compare")
        conn.execute(text("UPDATE agent_dispatch SET status='done' WHERE id=:id"), dict(id=disp))
        facts = [
            dict(side="old", document_id=str(doc_old), chunk=0, line=0, days=["2026-12-24", "2027-01-03"], quote="겨울방학 12/24~1/3", value="12/24~1/3", location=""),
            dict(side="new", document_id=str(doc_new), chunk=0, line=0, days=["2026-12-26", "2027-01-03"], quote="겨울방학 12/26~1/3", value="12/26~1/3", location=""),
        ]
        check_ports.open_document_check(conn, seed.ORG, disp, f"test-vac-{disp}", facts, dict(what="겨울방학", closed=True))
        # 이미 원장이 확정한 1/6 휴원의 옛 pending(1/6~1/7)은 1/7 준비물을 확인 중으로 막지 않아야 해요.
        occ_dec = uuid4()
        conn.execute(
            text(
                """INSERT INTO org_events (org_id,document_id,title,date,end_date,closed,kind,status,occasion,evidence,confirmed_by,confirmed_at)
                   VALUES (:org,:doc,'임시 휴원','2027-01-06','2027-01-06',true,'period','confirmed',:occ,CAST(:ev AS jsonb),:user,now())"""
            ),
            dict(org=seed.ORG, doc=doc_new, occ=occ_dec, ev=json.dumps({"chunk": 0, "line": 2}), user=seed.DIRECTOR),
        )
        conn.execute(
            text(
                """INSERT INTO org_events (org_id,document_id,title,date,end_date,closed,kind,status,occasion,evidence,confirmed_by,confirmed_at)
                   VALUES (:org,:doc,'임시 휴원','2027-01-06','2027-01-07',true,'period','pending',:occ,CAST(:ev AS jsonb),NULL,NULL)"""
            ),
            dict(org=seed.ORG, doc=doc_new, occ=occ_dec, ev=json.dumps({"chunk": 0, "line": 3})),
        )
    monkeypatch.setattr(service, "lines_for", lambda material, about: [])
    headers = {"Authorization": f"Bearer {issue_token(get_user(seed.PARENT))}"}

    # 12/31은 달력 closed_days에서도 빠지고, 준비물에서도 확인 중으로 답해요.
    cal = db_client.get("/api/v1/calendar?from=2026-12-30&to=2027-01-05", headers=headers)
    assert cal.status_code == 200, cal.text
    assert "2026-12-31" not in cal.json()["closed_days"]

    sup = db_client.get(f"/api/v1/children/{seed.CHILD}/supplies?date=2026-12-31", headers=headers)
    assert sup.status_code == 200, sup.text
    assert sup.json().get("closed", False) is False
    assert sup.json()["checking"] is True

    # 이미 확정한 1/6 휴원의 옛 pending(1/6~1/7) 때문에 1/7이 확인 중으로 막히면 안 돼요.
    sup_open = db_client.get(f"/api/v1/children/{seed.CHILD}/supplies?date=2027-01-07", headers=headers)
    assert sup_open.status_code == 200, sup_open.text
    assert sup_open.json().get("checking", False) is False


def test_long_vacation_includes_december_notice_with_month_end_effective_to(db_client, seeded_db, monkeypatch):
    """[TEST] #10 DB: 12월 가정통신문(effective_to=12/31)과 방학 안내(effective_to=1/3)에 적힌 1/4 개학 준비물을 놓치지 않아요."""
    monkeypatch.setattr(parent_ask, "kst_today", lambda: date(2026, 12, 30))
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET status='superseded' WHERE org_id=:org"), dict(org=seed.ORG))
        doc_dec = _insert_doc(
            conn, "[TEST] 12월 가정통신문", effective_from="2026-12-01", effective_to="2026-12-31",
            content="개학날(1/4) 준비물: 물통·실내화",
        )
        _insert_doc(
            conn, "[TEST] 겨울방학 안내", effective_from="2026-12-15", effective_to="2027-01-03",
            content="겨울방학 12/24~1/3, 개학일 여벌옷 챙겨 주세요",
        )
        _insert_doc(
            conn, "[TEST] 지난 11월 통신문", effective_from="2026-11-01", effective_to="2026-11-30",
            content="11월 소풍 안내",
        )
        conn.execute(
            text(
                """INSERT INTO org_events (org_id,document_id,title,date,end_date,closed,kind,status,occasion,evidence,confirmed_by,confirmed_at)
                   VALUES (:org,:doc,'겨울방학','2026-12-24','2027-01-03',true,'period','confirmed',:occ,'{}'::jsonb,:user,now())"""
            ),
            dict(org=seed.ORG, doc=doc_dec, occ=uuid4(), user=seed.DIRECTOR),
        )
    seen_titles = []

    def select(material, about):
        seen_titles.extend(d["title"] for d in material["documents"])
        return [dict(document_id=d["document_id"], document_title=d["title"], lines=["개학날(1/4) 준비물: 물통·실내화"])
                for d in material["documents"] if "12월 가정통신문" in d["title"]]

    monkeypatch.setattr(service, "lines_for", select)
    headers = {"Authorization": f"Bearer {issue_token(get_user(seed.PARENT))}"}
    resp = db_client.get(f"/api/v1/children/{seed.CHILD}/supplies?date=2026-12-31", headers=headers)
    assert resp.status_code == 200, resp.text
    assert "[TEST] 12월 가정통신문" in seen_titles
    assert "[TEST] 겨울방학 안내" in seen_titles
    assert "[TEST] 지난 11월 통신문" not in seen_titles
    assert resp.json()["items"] == [dict(document_title="[TEST] 12월 가정통신문", lines=["개학날(1/4) 준비물: 물통·실내화"])]
