"""[TEST] 보호자·반·적용일의 기존 note_materials 공개 범위를 그대로 써요."""
from datetime import date
from uuid import uuid4

from sqlalchemy import text

from app.core.auth import issue_token
from app.core.users import get_user
from app.mock import seed
from app.modules.daily_notes import parent_supplies as service


def test_supplies_reads_only_current_public_documents_for_the_child(db_client, seeded_db, monkeypatch):
    from app.core import parent_ask
    from app.core.db import holding
    day = date(2027, 1, 7)
    monkeypatch.setattr(parent_ask, "kst_today", lambda: date(2026, 12, 29))
    included = []
    with seeded_db.begin() as conn:
        for visibility, room, first, last, take in [
            ("parents", seed.CLASS_STAR, "2027-01-01", "2027-01-31", True),
            ("all", None, "2027-01-01", None, True),
            ("staff", seed.CLASS_STAR, "2027-01-01", None, False),
            ("parents", seed.CLASS_SUN, "2027-01-01", None, False),
            ("parents", seed.CLASS_STAR, "2026-12-01", "2027-01-06", False),
            ("parents", seed.CLASS_STAR, "2027-01-08", None, False),
        ]:
            doc = uuid4()
            conn.execute(text("""INSERT INTO documents (id,org_id,title,doc_type,visibility,source,effective_from,effective_to,status,ingest_status,content_sha256)
                VALUES (:doc,:org,:title,'schedule',:visibility,'uploaded',:first,:last,'active','succeeded',:sha)"""),
                dict(doc=doc, sha=str(doc), org=seed.ORG, title=f"[TEST] {doc}", visibility=visibility, first=first, last=last))
            conn.execute(text("INSERT INTO document_chunks (org_id,document_id,chunk_index,content) VALUES (:org,:doc,0,:content)"),
                         dict(org=seed.ORG, doc=doc, content="1/04~1/08은 겨울 생활입니다.\n- **물통·원 가방**"))
            if room:
                conn.execute(text("INSERT INTO document_classrooms (org_id,document_id,classroom_id) VALUES (:org,:doc,:room)"),
                             dict(org=seed.ORG, doc=doc, room=room))
            if take:
                included.append(str(doc))
    captured = []
    def select(material, about):
        assert not holding()
        captured.extend(material["documents"])
        return []
    monkeypatch.setattr(service, "lines_for", select)
    headers = {"Authorization": f"Bearer {issue_token(get_user(seed.PARENT))}"}
    response = db_client.get(f"/api/v1/children/{seed.CHILD}/supplies?date={day}", headers=headers)
    assert response.status_code == 200, response.text
    assert set(included) <= {doc["document_id"] for doc in captured}
    assert {doc["document_id"] for doc in captured if doc["title"].startswith("[TEST]")} == set(included)
    assert db_client.get(f"/api/v1/children/{seed.CHILD_OTHER}/supplies?date={day}", headers=headers).status_code == 404
