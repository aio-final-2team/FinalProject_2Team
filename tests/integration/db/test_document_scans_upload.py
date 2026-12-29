"""[TEST] 서류 그림 적재·가린 의심 줄 정정·실패 안내. CI에서 공용 시험 DB로 실행해요."""
from dataclasses import replace
from io import BytesIO
import json
from zipfile import ZipFile
import pytest
from PIL import Image
from sqlalchemy import text
from agents import page_read
from app.core import jobs, media
from app.core.constants import MAX_DOCUMENT_IMAGE_PAGES
from app.mock import seed
from app.modules.documents import answer, embedding
from tests.integration.db.test_doc_compare import BASE, headers


@pytest.fixture
def scans(db_client, seeded_db, monkeypatch, tmp_path):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(answer, "graph_enabled", lambda: True)
    monkeypatch.setattr(jobs, "dispatch", lambda *a, **k: None)
    monkeypatch.setattr(embedding, "index_document", lambda *a: None)
    monkeypatch.setattr(page_read, "_write", lambda *a, **k: {"text": "[TEST] 연락 010-1234-5678"})
    monkeypatch.setattr(page_read.jev, "probabilities", lambda images, questions: {"diff": .8, "0": .2} if "diff" in questions else {})
    output = BytesIO()
    Image.new("RGB", (60, 80), "white").save(output, "JPEG")
    def upload(kind="notice"):
        return db_client.post(BASE + "/documents", headers=headers(seed.DIRECTOR),
                             files={"file": ("[TEST].jpg", output.getvalue(), "image/jpeg")},
                             data=dict(doc_type=kind, visibility="all", effective_from="2027-01-01"))
    return upload


def test_phone_doubt_line_is_masked_and_can_be_corrected(db_client, seeded_db, scans):
    result = scans()
    assert result.status_code == 202, result.text
    doc = result.json()["document"]
    assert doc["ingest_status"] == "succeeded"
    line = doc["reading_review"]["lines"][0]
    assert line["text"] == "[TEST] 연락 [전화번호]"
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT content FROM document_chunks WHERE document_id=:doc"), dict(doc=doc["id"])) == line["text"]
    with ZipFile(media.path(f"_document_pages/{doc['id']}.zip")) as archive:
        assert "010-1234-5678" not in json.dumps(json.loads(archive.read("read.json")))
    url = f"{BASE}/documents/{doc['id']}/reading/{line['id']}"
    assert db_client.get(url + "/image", headers=headers(seed.DIRECTOR)).status_code == 200
    fixed = db_client.post(url, headers=headers(seed.DIRECTOR), json={"text": "[TEST] 연락처는 원에 확인해 주세요"})
    assert fixed.status_code == 200 and fixed.json()["reading_review"]["lines"] == [], fixed.text
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT content FROM document_chunks WHERE document_id=:doc"), dict(doc=doc["id"])) == "[TEST] 연락처는 원에 확인해 주세요"


@pytest.mark.parametrize("kind", ["notice", "law", "public_data", "consult_timetable"])
def test_unread_image_returns_failed_and_clear_message(db_client, scans, monkeypatch, kind):
    monkeypatch.setattr(page_read, "_write", lambda *a, **k: {"text": None})
    result = scans(kind)
    assert result.status_code == 202, result.text
    doc = result.json()["document"]
    assert doc["ingest_status"] == "failed" and doc["chunk_count"] == 0
    assert doc["error"]["message"] == "서류를 읽지 못했어요. 글씨가 또렷하게 보이게 다시 올려 주세요."
    assert db_client.get(f"{BASE}/documents/{doc['id']}", headers=headers(seed.DIRECTOR)).status_code == 404


@pytest.mark.parametrize("scan", [True, False], ids=["over_limit_scan_pages", "over_limit_text_pages"])
def test_over_limit_pdf_explains_the_scan_limit_but_keeps_text_uploads(db_client, scans, monkeypatch, scan):
    from pypdf import PdfReader, PdfWriter
    from tests.document_formats import document_bytes
    source = PdfReader(BytesIO(document_bytes("pdf", "" if scan else "[TEST] text on every page")))
    writer, output = PdfWriter(), BytesIO()
    for _ in range(MAX_DOCUMENT_IMAGE_PAGES + 1):
        writer.add_page(source.pages[0])
    writer.write(output)
    monkeypatch.setattr(page_read, "_write", lambda *a, **k: pytest.fail("[TEST] 한도를 넘은 PDF는 그림 AI를 부르지 않아요"))
    result = db_client.post(BASE + "/documents", headers=headers(seed.DIRECTOR),
                           files={"file": ("[TEST] over-limit.pdf", output.getvalue(), "application/pdf")},
                           data={"doc_type": "notice", "visibility": "parents", "effective_from": "2027-01-01"})
    assert result.status_code == 202, result.text
    doc = result.json()["document"]
    if scan:
        assert doc["ingest_status"] == "failed"
        assert doc["error"]["message"] == f"스캔한 서류는 한 번에 {MAX_DOCUMENT_IMAGE_PAGES}쪽까지 읽어요. 나눠서 올려 주세요."
    else:
        assert doc["ingest_status"] == "succeeded" and doc["chunk_count"] > 0 and doc["error"] is None
