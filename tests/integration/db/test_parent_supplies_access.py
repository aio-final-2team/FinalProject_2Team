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


def test_supplies_model_call_records_one_row_with_scope_and_no_text(db_client, seeded_db, monkeypatch):
    import json
    from agents.ask import SITES
    from agents.llm import OpenAIModel
    from app.core import parent_ask
    from app.core.db import holding
    day = date(2027, 1, 7)
    document = uuid4()
    original = "[TEST] 1/7은 물통·원 가방을 가져가요."
    monkeypatch.setattr(parent_ask, "kst_today", lambda: date(2026, 12, 29))
    with seeded_db.begin() as conn:
        # 가상 원 자료 하나만 남겨 번호가 시험 자료와 정확히 이어지게 해요.
        conn.execute(text("UPDATE documents SET status='superseded' WHERE org_id=:org"), dict(org=seed.ORG))
        conn.execute(text("""INSERT INTO documents(id,org_id,title,doc_type,visibility,source,effective_from,status,ingest_status,content_sha256)
            VALUES (:doc,:org,'[TEST] 1월 안내','notice','parents','uploaded','2027-01-01','active','succeeded',:sha)"""),
            dict(doc=document, org=seed.ORG, sha=str(document)))
        conn.execute(text("INSERT INTO document_chunks(org_id,document_id,chunk_index,content) VALUES (:org,:doc,0,:content)"),
                     dict(org=seed.ORG, doc=document, content=original))
        conn.execute(text("DELETE FROM ai_runs WHERE org_id=:org"), dict(org=seed.ORG))
    raw = json.dumps({"lines": [1]})
    calls = []
    def answer(self, system, user):
        assert not holding() and self.timeout == 20.0
        assert "하늘" not in user and "보호자" not in user
        calls.append((system, user))
        return raw
    monkeypatch.setattr(OpenAIModel, "_call", answer)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    headers = {"Authorization": f"Bearer {issue_token(get_user(seed.PARENT))}"}
    response = db_client.get(f"/api/v1/children/{seed.CHILD}/supplies?date={day}", headers=headers)
    assert response.status_code == 200 and response.json()["items"] == [dict(document_title="[TEST] 1월 안내", lines=[original])]
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT * FROM ai_runs WHERE org_id=:org"), dict(org=seed.ORG)).mappings().all()
    [row] = rows
    assert len(calls) == 1 and SITES["보호자 준비물 찾기"].timeout == 20.0
    assert (row["org_id"], row["child_id"], row["feature"], row["role"], row["target_type"]) == (
        seed.ORG, seed.CHILD, "request", "writer", "parent_supplies")
    assert row["outcome"] == "ok" and row["input_chars"] > 0 and row["output_chars"] == len(raw)
    assert len(row["output_sha"]) == 64 and row["detail"] is None
    stored = json.dumps(dict(row), ensure_ascii=False, default=str)
    assert original not in stored and "하늘" not in stored and raw not in stored
