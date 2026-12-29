"""[TEST] 가상 PDF로 새 한도·가림·동시 읽기를 확인해요. 외부 AI·DB는 안 써요."""
from hashlib import sha256
from io import BytesIO
from threading import Barrier
from zipfile import ZipFile

import pytest
from PIL import Image

from agents import page_read
from agents.photos import faces
from app.core import document_text, page_images
from app.core.constants import MAX_DOCUMENT_IMAGE_PAGES
from app.modules.documents.parsing import DocumentFormatError
from tests.unit.test_page_images import pdf


def test_scan_pages_keep_all_page_numbers(monkeypatch, tmp_path):
    monkeypatch.setattr(page_read, "ask", lambda *a, **k: {"text": "[TEST] 가상 서류"})
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a, **k: {"diff": .1})
    monkeypatch.setattr(page_images.media, "path", lambda path: tmp_path / path)
    for count in (7, 8, 12):
        result = page_images.finish(page_read.read("[TEST].pdf", pdf(pages=count, scan=True), []))
        assert len(result["images"]) == count and result["unread"] == result["skipped"] == result["marks"] == []
        assert list(result["raw"]) == list(range(1, count + 1))
        page_images.store("[TEST]", b"", [], result=result)
        with ZipFile(page_images.media.path("_document_pages/[TEST].zip")) as archive:
            assert [name for name in archive.namelist() if name.endswith(".jpg")] == [f"{n}.jpg" for n in range(1, count + 1)]


def test_text_pages_keep_name_phone_and_face_masks(monkeypatch):
    monkeypatch.setattr(faces, "real", lambda: True)
    # 가상 검출 상자 안은 덮고, 같은 사진의 다른 자리는 보존해요.
    monkeypatch.setattr(faces, "boxes", lambda image: [(40*200/110, 495*200/110, 60*200/110, 515*200/110)])
    baseline = page_images.masked_pages(pdf(picture=350), ["김하늘", "하늘"])[0]
    images = page_images.masked_pages(pdf(pages=12, picture=350), ["김하늘", "하늘"])
    assert len(images) == 12 and images[0] == baseline
    assert len({sha256(image).hexdigest() for image in images[1:]}) == 1
    for data in images:
        with Image.open(BytesIO(data)) as image:
            assert image.getpixel((87, 918)) == (255, 255, 255)
    with Image.open(BytesIO(images[0])) as image:
        assert max(image.getpixel((182, 918))) < 10
    # 실제 가림 함수의 이름·전화번호 결과도 모든 뒤쪽 쪽에서 앞쪽과 같아요.
    assert page_images.masked_pages(pdf(pages=12), ["김하늘", "하늘"]) == [
        page_images.masked_pages(pdf(), ["김하늘", "하늘"])[0]] * 12


def test_over_limit_scan_message_follows_constant_and_text_still_reads(monkeypatch):
    assert MAX_DOCUMENT_IMAGE_PAGES == 12
    with pytest.raises(DocumentFormatError, match="한 번에 12쪽까지"):
        document_text.extract_text("[TEST].pdf", pdf(pages=13, scan=True))
    skipped = []
    assert page_images.masked_pages(pdf(pages=13), [], skipped=skipped) == []
    assert skipped == list(range(1, 14))
    assert document_text.extract_text("[TEST].pdf", pdf(pages=13)).strip()
    monkeypatch.setattr(document_text, "MAX_DOCUMENT_IMAGE_PAGES", 2)
    with pytest.raises(DocumentFormatError, match="한 번에 2쪽까지"):
        document_text.extract_text("[TEST].pdf", pdf(pages=3, scan=True))


def test_twelve_pages_start_together_and_keep_order(monkeypatch):
    barrier = Barrier(12)
    monkeypatch.setattr(page_images, "pages", lambda *a, **k: [str(n).encode() for n in range(1, 13)])
    def ask(*args, **kwargs):
        barrier.wait(2)
        return {"text": kwargs["images"][0].decode()}
    monkeypatch.setattr(page_read, "ask", ask)
    monkeypatch.setattr(page_read.jev, "probabilities", lambda *a, **k: {"diff": .1})
    result = page_read.read("[TEST].pdf", b"", [])
    assert result["text"] == "\n\n".join(str(n) for n in range(1, 13))
    assert result["marks"] == [] and page_read.BUDGET == 45
