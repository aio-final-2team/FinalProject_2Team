"""읽기 실패는 응답으로 알리되 자료·대상 반·조각은 남기지 않아요."""

from uuid import UUID

import pytest
from sqlalchemy import text

from app import backend
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_resources import upload


@pytest.fixture(autouse=True, params=["mock", "db"])
def document_backend(request, monkeypatch):
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.documents import documents
    else:
        from app.mock import documents
        users = store
    monkeypatch.setattr(backend, "documents", documents)
    monkeypatch.setattr(backend, "users", users)
    return request.param


@pytest.mark.parametrize("scoped", [False, True])
def test_unreadable_upload_leaves_no_rows_and_retry_can_succeed(
    client, teacher, director, document_backend, scoped,
):
    old = upload(client, director, content=b"[TEST] keep current document").json()["document"]
    before = {r["id"] for r in client.get(BASE + "/documents?size=100", headers=director).json()["items"]}
    targets = {"classroom_ids[]": str(seed.CLASS_STAR)} if scoped else {}
    content = "[TEST] 다른 행사 안내문".encode("euc-kr")
    for _ in range(2):
        response = upload(client, director, "[TEST] unreadable.txt", content,
                          replaces_document_id=old["id"], **targets)
        assert response.status_code == 202, response.text
        failed = response.json()["document"]
        assert failed["ingest_status"] == "failed" and failed["chunk_count"] == 0
        assert failed["error"] == {"code": "UPSTREAM_UNAVAILABLE", "message": "UTF-8 글 파일이 아니에요"}
        assert failed["supersedes_id"] is None
        assert failed["classroom_ids"] == ([str(seed.CLASS_STAR)] if scoped else [])
        for actor in (teacher, director):
            err(client.get(f"{BASE}/documents/{failed['id']}", headers=actor), 404, "NOT_FOUND")
        assert {r["id"] for r in client.get(BASE + "/documents?size=100", headers=director).json()["items"]} == before
        if document_backend == "db":
            from app.core.db import transaction
            with transaction() as connection:
                for table, key in (("documents", "id"), ("document_classrooms", "document_id"),
                                   ("document_chunks", "document_id")):
                    assert connection.scalar(text(f"SELECT count(*) FROM {table} WHERE {key}=:id"),
                                             {"id": failed["id"]}) == 0
        else:
            assert UUID(failed["id"]) not in store.state().documents
            assert UUID(failed["id"]) not in store.state().document_classrooms
            assert not any(c.document_id == UUID(failed["id"]) for c in store.state().chunks.values())
    assert client.get(f"{BASE}/documents/{old['id']}", headers=teacher).json()["document"]["status"] == "active"
    retried = upload(client, director, "[TEST] readable.txt", content.decode("euc-kr").encode(),
                     replaces_document_id=old["id"], **targets)
    assert retried.status_code == 202 and retried.json()["document"]["ingest_status"] == "succeeded"
    assert retried.json()["document"]["supersedes_id"] == old["id"]
