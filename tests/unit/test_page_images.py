"""[TEST] 지어낸 유치원의 선 없는 달력만 사용해요. 바깥 AI는 부르지 않아요."""
from pathlib import Path
import pypdfium2 as pdfium
from io import BytesIO
import math
import pdfplumber
from PIL import Image
from app.core import page_images
from app.core.constants import MAX_DOCUMENT_IMAGE_PAGES
from agents.photos import faces
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
def pdf(pages=1, scan=False, picture=0):
    with pdfium.PdfDocument.new() as doc, pdfium.PdfDocument(Path(__file__).parents[1] / "fixtures/page_images/calendar.pdf") as source:
        for _ in range(pages):
            if scan:
                doc.new_page(400, 400).close()
            else:
                doc.import_pages(source)
        if picture:
            page = doc[0]
            image = pdfium.PdfImage.new(doc)
            image.set_bitmap(pdfium.PdfBitmap.from_pil(Image.new("RGB", (1, 1), "black")))
            image.set_matrix(pdfium.PdfMatrix(picture, 0, 0, picture, 20, 20))
            page.insert_obj(image)
            page.gen_content()
            page.close()
        output = BytesIO()
        doc.save(output)
        return output.getvalue()
def test_white_pixels_and_fallbacks(tmp_path, monkeypatch):
    data = pdf(picture=70)
    with pdfplumber.open(BytesIO(data)) as doc:
        chars = doc.pages[0].chars
        original = doc.pages[0].to_image(resolution=200).original.convert("RGB")
    masked = Image.open(BytesIO(page_images.masked_pages(data, ["김하늘", "하늘"])[0]))
    private = [c for c in chars if (60 < c["top"] < 75 or c["top"] > 150) and c["text"].strip()]
    assert len(private) == 20
    for char in private:
        box = tuple(fn(v * 200/72) for fn, v in zip((math.ceil, math.ceil, math.floor, math.floor), (char["x0"], char["top"], char["x1"], char["bottom"])))
        assert original.crop(box).getextrema()[0][0] < 240 and masked.crop(box).getextrema()[0][0] >= 250
    assert masked.getpixel((109, 927)) == (255, 255, 255)
    for value in (pdf(pages=MAX_DOCUMENT_IMAGE_PAGES + 1), pdf(picture=350), b"broken pdf"):
        assert page_images.masked_pages(value, []) == []
    monkeypatch.setattr(page_images.media, "path", lambda name: tmp_path / name)
    page_images.store("doc", data, ["김하늘", "하늘"])
    assert len(page_images.load("doc")) == 1 and page_images.missing("doc", kind="partial") == [1]
    page_images.remove("doc")
    assert page_images.load("doc") == []
def test_pagewise_faces_and_background(monkeypatch, tmp_path):
    monkeypatch.setattr(faces, "real", lambda: True)
    monkeypatch.setattr(faces, "boxes", lambda image: [tuple(v*200/110 for v in (40, 495, 60, 515))])
    skipped = []
    image = Image.open(BytesIO(page_images.masked_pages(pdf(picture=350), [], skipped=skipped)[0]))
    assert skipped == [] and image.getpixel((87, 918)) == (255, 255, 255) and max(image.getpixel((182, 918))) < 10
    output = BytesIO()
    with pdfium.PdfDocument(pdf()) as text, pdfium.PdfDocument(pdf(scan=True)) as scan, pdfium.PdfDocument.new() as mixed:
        mixed.import_pages(text)
        mixed.import_pages(scan)
        mixed.import_pages(text)
        mixed.save(output)
    assert len(page_images.masked_pages(output.getvalue(), [], skipped=skipped)) == 3 and skipped == []
    monkeypatch.setattr(page_images.media, "path", lambda name: tmp_path / name)
    page_images.store("mixed", output.getvalue(), [])
    assert page_images.missing("mixed") == [] and len(page_images.load("mixed")) == 3
    page_images.store("over_limit", pdf(pages=MAX_DOCUMENT_IMAGE_PAGES + 1), [])
    assert page_images.load("over_limit") == [] and page_images.missing("over_limit") == [] and page_images.missing("over_limit", kind="partial") == []
    monkeypatch.setattr(pdfplumber.page.Page, "to_image", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("[TEST] render")))
    page_images.store("failed", pdf(), [])
    assert page_images.load("failed") == [] and page_images.missing("failed") == [] and page_images.missing("failed", kind="partial") == []
    monkeypatch.undo()
    with patch.object(faces, "_model", return_value=SimpleNamespace(detect=lambda *a, **k: (np.array([[1, 2, 3, 4, .49], [5, 6, 7, 8, .5]]), None))):
        assert np.array(faces.boxes(image)).tolist() == [[5., 6., 7., 8.]]
