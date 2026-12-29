"""[TEST] 합성 서류만 사용해 입력→기존 읽기→저장 경계까지 확인해요. 바깥 AI는 안 불러요."""
from dataclasses import replace
from datetime import date
from io import BytesIO
from hashlib import sha256
from zipfile import ZipFile
import json
import pypdfium2 as pdfium
import pytest
from PIL import Image
from agents import page_read, event_confirm
from agents.photos import faces
from app.core import config, page_images
from app.core.document_text import UNREAD_DOCUMENT, extract_text
from app.modules.documents import ingest, reading_review
from app.modules.documents.parsing import DocumentFormatError
from tests.unit.test_page_images import pdf


def picture(size=(80, 40), fmt="JPEG", orientation=None):
    output = BytesIO()
    exif = Image.Exif()
    if orientation:
        exif[274] = orientation
    Image.new("RGB", size, "black").save(output, fmt, **({"exif": exif} if fmt == "JPEG" else {}))
    return output.getvalue()


def row(name="[TEST].jpg", kind="notice"):
    return dict(title=name, id="doc", doc_type=kind, org_id="org", classroom_ids=[], effective_from=date(2027, 1, 1),
                visibility="all", source="uploaded", is_virtual=False, content_sha256="[TEST]")


def ai(monkeypatch, answer):
    monkeypatch.setattr(page_read, "ask", answer)
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a, **k: {"diff": .1})


def test_scan_is_sent_at_200dpi_without_name_or_face_masks(monkeypatch):
    ai(monkeypatch, lambda *a, **k: {"text": "[TEST] 서류"})
    monkeypatch.setattr(faces, "real", lambda: pytest.fail("[TEST] 스캔 얼굴 가림은 안 해요"))
    data = pdf(scan=True, picture=350)
    result = page_images.finish(page_read.read("[TEST].pdf", data, ["[TEST]"]))
    image = Image.open(BytesIO(result["images"][0]))
    assert image.size == (1112, 1112) and max(image.getpixel((200, 200))) < 10
    assert result["text"] == "[TEST] 서류" and result["unread"] == [] and result["marks"] == []


@pytest.mark.parametrize("suffix,fmt", [("jpg", "JPEG"), ("jpeg", "JPEG"), ("png", "PNG"), ("webp", "WEBP")])
def test_images_are_one_page_with_empty_extracted_text(suffix, fmt):
    data = picture(fmt=fmt)
    assert extract_text(f"[TEST].{suffix}", data) == ""
    images = page_images.pages(f"[TEST].{suffix.upper()}", data, [])
    image = Image.open(BytesIO(images[0]))
    assert len(images) == 1 and image.mode == "RGB" and image.size == (80, 40)


def test_exif_direction_and_large_image_downscale():
    for data, size in [(picture(orientation=6), (40, 80)), (picture((3000, 1500)), (2400, 1200))]:
        result = page_images.pages("[TEST].jpg", data, [])
        with Image.open(BytesIO(result[0])) as image:
            assert image.size == size and not image.getexif()


@pytest.mark.parametrize("data", [b"[TEST] fake image", b"%PDF-fake", picture(fmt="GIF")])
def test_disguised_images_are_rejected(data):
    with pytest.raises(DocumentFormatError, match=UNREAD_DOCUMENT):
        extract_text("[TEST].jpg", data)
    with pytest.raises(DocumentFormatError, match=UNREAD_DOCUMENT):
        page_images.pages("[TEST].jpg", data, [])


def test_mixed_pages_keep_unread_first_page_and_second_image_number(monkeypatch, tmp_path):
    output = BytesIO()
    with pdfium.PdfDocument.new() as doc, pdfium.PdfDocument(pdf(scan=True, picture=350)) as scan, pdfium.PdfDocument(pdf()) as text:
        doc.import_pages(scan)
        doc.import_pages(text)
        doc.save(output)
    first = page_images.masked_pages(pdf(scan=True, picture=350), [])[0]
    ai(monkeypatch, lambda *a, **k: {"text": None if k["images"][0] == first else "[TEST] 둘째 쪽"})
    result = page_images.finish(page_read.read("[TEST].pdf", output.getvalue(), []))
    assert result["unread"] == [1] and result["skipped"] == []
    assert result["text"].strip() == "[TEST] 둘째 쪽" and not result["marks"]
    monkeypatch.setattr(page_images.media, "path", lambda path: tmp_path / path)
    page_images.store("doc", output.getvalue(), [], result=result)
    with ZipFile(page_images.media.path("_document_pages/doc.zip")) as archive:
        assert archive.read("1.jpg") == result["images"][0]
        assert archive.read("2.jpg") == result["images"][1]
        assert json.loads(archive.read("unread.json")) == [1]
    captured = []
    monkeypatch.setattr(event_confirm.jev, "probabilities", lambda images, questions: (captured.extend(images), {"all": 1})[1])
    assert event_confirm.confirm(page_images.load("doc"), [dict(id="event", question="[TEST] 둘째 쪽")])["event"]["passed"]
    assert captured == result["images"]
    result["doubt"] = [dict(page=2, text="[TEST] 둘째 쪽", box=None)]
    page_images.store("doc", b"", [], result=result)
    monkeypatch.setattr(reading_review, "_allowed", lambda *a: None)
    expected = BytesIO()
    Image.open(BytesIO(result["images"][1])).save(expected, "JPEG", quality=95, subsampling=0)
    assert reading_review.image(None, "doc", 0) == expected.getvalue()


def test_only_real_extracted_fallback_gets_text_only_and_whole_failure_message(monkeypatch):
    ai(monkeypatch, lambda *a, **k: {"text": None})
    result = page_images.finish(page_read.read("[TEST].pdf", pdf(), []))
    assert result["unread"] == [] and [m["page"] for m in result["marks"]] == [1]
    for name, data in [("[TEST].pdf", pdf(scan=True)), ("[TEST].jpg", picture())]:
        result = page_images.finish(page_read.read(name, data, []))
        assert result["unread"] == [1] and result["marks"] == []
        with pytest.raises(DocumentFormatError, match=UNREAD_DOCUMENT):
            ingest._parsed_from_upload(row(name), data)
    for kind in ("law", "public_data", "consult_timetable"):
        with pytest.raises(DocumentFormatError, match=UNREAD_DOCUMENT):
            ingest._parsed_from_upload(row(kind=kind), picture())
    monkeypatch.setattr(config, "settings", replace(config.settings, event_page_images=False))
    result = page_images.finish(page_read.read("[TEST].jpg", picture(), []))
    assert result["unread"] == [1] and result["marks"] == []


def test_transcribed_sensitive_line_matches_stored_line_for_correction():
    value = "[TEST] 연락 010-1234-5678 주민 900101-1234567 계좌 123-45-678901"
    reading = dict(text=value, texts=[""], skipped=[], unread=[], marks=[], doubt=[dict(page=1, text=value)])
    page_images.finish(reading)
    parsed = ingest._parsed_from_upload(row(), b"", reading["text"])
    saved = parsed.chunks[0].content
    assert saved == reading["doubt"][0]["text"]
    assert "010-1234-5678" not in saved and "900101-1234567" not in saved and "123-45-678901" not in saved
    reading_review._positions(reading, [dict(id=7, content=saved)])
    assert reading["doubt"][0]["target"] == [7, 0]


def test_text_pdf_masked_jpeg_matches_baseline_bytes(monkeypatch):
    monkeypatch.setattr(faces, "real", lambda: False)
    assert sha256(page_images.masked_pages(pdf(), ["김하늘", "하늘"])[0]).hexdigest() == "e8a4ea6a790a549e1f95d3b5dca7290fd2f360f9984303a5f34f76f92ea57bc9"
