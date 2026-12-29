"""[TEST] PDF 그림은 자료 상세·사진 주소로 열리지 않고, 자료 삭제 때 사라져요."""
from dataclasses import replace
import json
from zipfile import ZipFile
import pytest
from agents import event_book, event_confirm, page_read
from sqlalchemy import text
from app.core import config, db, media, page_images, users
from app.mock import seed
from app.modules.documents import documents
from tests.integration import event_ledger
from tests.integration.db.test_doc_compare import BASE, headers
from tests.unit.test_page_images import pdf
@pytest.mark.parametrize("kind", ["notice", "schedule", "menu", "policy"])
def test_upload_scope_and_delete(db_client, seeded_db, monkeypatch, tmp_path, kind):
    event_ledger.use(monkeypatch)
    monkeypatch.setattr(event_book, "read", lambda data, **_: event_ledger.read(data))
    monkeypatch.setattr(event_confirm, "confirm", lambda images, items, **_: {q["id"]: {"passed": True, "score": None} for q in items})
    def copy(*a, **k):
        assert not db.holding() and k["images"]
        return {"text": "## [TEST] 옮긴 글\n- 소풍: 2027-01-07"}
    monkeypatch.setattr(page_read, "ask", copy)
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a, **k: {"diff": .1})
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    response = db_client.post(BASE + "/documents", headers=headers(seed.DIRECTOR), files={"file": ("[TEST] calendar.pdf", pdf(), "application/pdf")},
        data=dict(doc_type=kind, visibility="all", effective_from="2027-01-01"))
    assert response.status_code == 202, response.text
    doc = response.json()["document"]["id"]
    assert len(page_images.load(doc)) == 1
    with seeded_db.connect() as conn:
        assert "- 소풍: 2027-01-07" in "\n".join(conn.scalars(text("SELECT content FROM document_chunks WHERE document_id=:doc"), dict(doc=doc)))
    with ZipFile(media.path(f"_document_pages/{doc}.zip")) as archive:
        assert json.loads(archive.read("read.json")) == dict(doubt=[], marks=[])
    for key in (seed.PARENT, seed.NEIGHBORHOOD_PARENT):
        detail = db_client.get(f"{BASE}/documents/{doc}", headers=headers(key))
        assert detail.status_code == (404 if key == seed.NEIGHBORHOOD_PARENT else 200)
        assert "_document_pages" not in detail.text and "image_url" not in detail.text
        for url in (f"{BASE}/photos/{doc}/file", f"{BASE}/class-photos/{doc}/file", f"/media/_document_pages/{doc}.zip"):
            assert db_client.get(url, headers=headers(key)).status_code in (403, 404)
    monkeypatch.setattr(config, "settings", replace(config.settings, event_page_images=False))
    assert page_images.load(doc) == []
    monkeypatch.setattr(config, "settings", replace(config.settings, event_page_images=True))
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET ingest_status='failed' WHERE id=:doc"), dict(doc=doc))
    documents.discard_failed(users.get_user(seed.DIRECTOR), doc)
    assert page_images.load(doc) == [] and not media.path(f"_document_pages/{doc}.zip").exists()

@pytest.mark.parametrize("mode", ["fail", "jev_fail", "consult"])
def test_upload_fallback_marks_and_consult_unchanged(db_client, monkeypatch, tmp_path, mode):
    from app.modules.documents import answer
    monkeypatch.setattr(answer, "graph_enabled", lambda: True)
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    def copy(*a, **k):
        assert not db.holding()
        if mode == "consult":
            pytest.fail("[TEST] consult must use extract_text")
        return {"text": None if mode == "fail" else "[TEST] 옮긴 글"}
    monkeypatch.setattr(page_read, "ask", copy)
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a, **k: {})
    response = db_client.post(BASE + "/documents", headers=headers(seed.DIRECTOR), files={"file": ("[TEST] fallback.pdf", pdf(), "application/pdf")}, data=dict(doc_type="consult_timetable" if mode == "consult" else "notice", visibility="all", effective_from="2027-01-01"))
    assert response.status_code == 202 and response.json()["document"]["ingest_status"] == "succeeded", response.text
    path = media.path(f"_document_pages/{response.json()['document']['id']}.zip")
    if mode == "consult":
        assert not path.exists()
    else:
        with ZipFile(path) as archive:
            assert {m["kind"] for m in json.loads(archive.read("read.json"))["marks"]} == {"text_only" if mode == "fail" else "unverified"}
