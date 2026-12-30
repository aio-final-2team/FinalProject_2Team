"""C1 DB 적재: 추출한 글의 저장·실패 이력·기존 충돌 검사를 확인한다."""

import pytest
from sqlalchemy import text

from app.core.constants import MAX_DOCUMENT_BYTES
from app.mock import seed
from tests.document_formats import archive_bytes, document_bytes, rejection_cases
from tests.integration.api.conftest import _login
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_resources import upload
from tests.integration.db.test_documents_t20 import WINTER_1226


@pytest.fixture
def teacher(db_client):
    return _login(db_client, "teacher01")


@pytest.fixture
def director(db_client):
    return _login(db_client, "director01")


def test_document_upload_formats_store_text_and_dedupe(db_client, teacher, director, seeded_db):
    for suffix in ("pdf", "docx", "hwpx"):
        content = document_bytes(suffix)
        response = upload(db_client, director, "[TEST]." + suffix, content)
        doc = response.json()["document"]
        assert response.status_code == 202 and doc["ingest_status"] == "succeeded" and doc["error"] is None
        detail = db_client.get(f"{BASE}/documents/{doc['id']}", headers=teacher).json()["document"]
        with seeded_db.connect() as connection:
            stored = connection.scalars(text("SELECT content FROM document_chunks WHERE document_id=:id ORDER BY chunk_index"),
                                        {"id": doc["id"]}).all()
        assert stored == [c["content"] for c in detail["chunks"]]
        assert "[TEST] picnic supplies" in stored[0] and "not body text" not in stored[0]
        duplicate = upload(db_client, director, "again." + suffix, content)
        assert duplicate.status_code == 200 and duplicate.json()["document"]["id"] == doc["id"]
    parent = _login(db_client, "parent01")
    err(upload(db_client, parent, "[TEST].pdf", document_bytes("pdf")), 403, "FORBIDDEN_ROLE")
    err(upload(db_client, teacher, "[TEST].hwpx", document_bytes("hwpx"),
               **{"classroom_ids[]": str(seed.CLASS_SUN)}), 404, "NOT_FOUND")
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='permission_denied'")) == 1


def test_document_upload_formats_failure_events(db_client, director, seeded_db):
    for filename, content, message in rejection_cases():
        response = upload(db_client, director, filename, content)
        doc = response.json()["document"]
        assert response.status_code == 202 and doc["ingest_status"] == "failed" and doc["chunk_count"] == 0
        assert doc["error"] == {"code": "UPSTREAM_UNAVAILABLE", "message": message}
        with seeded_db.connect() as connection:
            detail = connection.scalar(text("SELECT detail FROM events WHERE action='tool_failed' AND detail->>'document_id'=:id"),
                                       {"id": doc["id"]})
        assert {key: detail[key] for key in ("code", "message")} == doc["error"]


def test_document_upload_formats_archive_total_limit(db_client, director, seeded_db):
    for suffix in ("docx", "hwpx"):
        packed = archive_bytes({"one": b"a" * (MAX_DOCUMENT_BYTES // 2),
                                "two": b"b" * (MAX_DOCUMENT_BYTES // 2 + 1), "format": suffix})
        response = upload(db_client, director, "packed." + suffix, packed)
        doc = response.json()["document"]
        assert response.status_code == 202 and doc["ingest_status"] == "failed" and doc["chunk_count"] == 0
        assert doc["error"] == {"code": "UPSTREAM_UNAVAILABLE", "message": "자료 파일은 2MiB 이하여야 해요."}
    err(upload(db_client, director, "large.pdf", b"a" * (MAX_DOCUMENT_BYTES + 1)), 413, "VALIDATION_FAILED")
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM documents WHERE title='large.pdf'")) == 0


def test_hwpx_upload_is_used_next_to_a_disagreeing_document(db_client, teacher, director):
    old = upload(db_client, director, content="## 일정\n- 겨울방학: 2026년 12월 24일\n".encode()).json()["document"]
    content = document_bytes("hwpx", WINTER_1226)
    response = upload(db_client, director, "[TEST] 일정.hwpx", content)
    doc = response.json()["document"]
    assert response.status_code == 202 and doc["ingest_status"] == "succeeded"
    assert doc["status"] == "active" and doc["supersedes_id"] is None
    assert db_client.get(f"{BASE}/documents/{old['id']}", headers=teacher).json()["document"]["status"] == "active"


def test_uploaded_document_is_searchable_by_meaning(db_client, director, seeded_db, monkeypatch):
    """올린 자료도 벡터가 생겨요. 그때 모델이 죽어 있었으면 점검이 뒤에 채워요."""
    from app.modules.documents import embedding

    monkeypatch.setattr(embedding, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "_encode", lambda texts: [[1.0] + [0.0] * 1023 for _ in texts])
    empty = text("SELECT count(*) FROM document_chunks WHERE document_id=:id AND embedding IS NULL")
    first = upload(db_client, director, "[TEST]a.pdf", document_bytes("pdf")).json()["document"]["id"]
    with seeded_db.connect() as connection:
        assert connection.scalar(empty, {"id": first}) == 0
        assert connection.scalar(text("SELECT DISTINCT embedding_version FROM document_chunks WHERE document_id=:id"),
                                 {"id": first}) == embedding.VERSION
    monkeypatch.setattr(embedding, "_encode", lambda texts: [])
    second = upload(db_client, director, "[TEST]b.docx", document_bytes("docx")).json()["document"]
    assert second["ingest_status"] == "succeeded"
    monkeypatch.setattr(embedding, "_encode", lambda texts: [[1.0] + [0.0] * 1023 for _ in texts])
    for _ in range(200):
        if not embedding.sweep_missing():
            break
    with seeded_db.connect() as connection:
        assert connection.scalar(empty, {"id": second["id"]}) == 0


@pytest.mark.parametrize("bad", ["error", "nan"])
def test_one_broken_chunk_does_not_block_the_rest(db_client, director, seeded_db, monkeypatch, caplog, bad):
    """[TEST] 한 조각이 늘 실패해도 나머지는 채워지고, 로그에는 조각 id와 오류 종류만 남아요."""
    from types import SimpleNamespace
    from app.modules.documents import embedding

    def encode(texts, **_):
        if any("MARK" in value for value in texts):
            if bad == "error":
                raise RuntimeError("[TEST] " + texts[0])
            return [[float("nan")] * 1024 for _ in texts]
        return [[1.0] + [0.0] * 1023 for _ in texts]

    monkeypatch.setattr(embedding, "_unusable", set(), raising=False)
    monkeypatch.setattr(embedding, "_recent", {})
    doc = upload(db_client, director, content="## 일정\n- [TEST] 소풍\n".encode()).json()["document"]["id"]
    with seeded_db.begin() as connection:
        # 늘 실패하는 조각 뒤에 두 묶음 넘게 쌓아요.
        connection.execute(text("UPDATE document_chunks SET embedding=NULL"))
        connection.execute(text("""INSERT INTO document_chunks (org_id,document_id,chunk_index,location,content)
            SELECT org_id,id,1000+n,'[TEST]',CASE WHEN n=0 THEN 'MARK 비밀 글' ELSE '[TEST] '||n END
            FROM documents, generate_series(0,40) n WHERE id=:id ORDER BY n"""), {"id": doc})
    monkeypatch.setattr(embedding, "enabled", lambda: True)

    def broken_model():
        raise OSError("[TEST] 모델 없음")
    monkeypatch.setattr(embedding, "_model", broken_model)
    assert embedding.sweep_missing() == 0  # 모델이 없으면 조각 탓으로 보지 않아요.
    monkeypatch.setattr(embedding, "_model", lambda: SimpleNamespace(encode=encode))
    with caplog.at_level("WARNING", logger=embedding.__name__):
        for _ in range(200):
            if not embedding.sweep_missing():
                break
    with seeded_db.connect() as connection:
        left = connection.scalars(text("SELECT content FROM document_chunks WHERE embedding IS NULL")).all()
        broken = connection.scalar(text("SELECT id FROM document_chunks WHERE content LIKE 'MARK%'"))
    assert left == ["MARK 비밀 글"]
    kind = "RuntimeError" if bad == "error" else "ValueError"
    assert [r.getMessage() for r in caplog.records if r.name == embedding.__name__] == [
        f"자료 벡터 계산 실패 chunk={broken} error_type={kind}"]
