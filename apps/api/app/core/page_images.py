"""자료 쪽 그림을 MEDIA_DIR에 비공개로 둬요. 글자 PDF만 가리고 스캔·찍은 서류는 그대로 읽어요."""
from io import BytesIO
from zipfile import ZipFile
import logging
import json
from pathlib import PurePath
from PIL import Image, ImageDraw
import pdfplumber
from app.core import config, media
from app.core.constants import MAX_DOCUMENT_IMAGE_PAGES
from app.core.memory_rules import mask_child_names
from agents.guardrails.sensitive import SENSITIVE, mask_sensitive
from app.core.document_text import IMAGE_SUFFIXES, document_image
from agents.photos import faces

log = logging.getLogger(__name__)

def pages(filename, data, names, *, texts=None, **notes):
    if PurePath(filename).suffix.lower() in IMAGE_SUFFIXES:
        image = document_image(data)
        image.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, "JPEG", quality=95, subsampling=0)
        image.close()
        if texts is not None:
            texts.append("")
        if not config.settings.event_page_images:
            notes.setdefault("skipped", []).append(1)
            return []
        return [output.getvalue()]
    images = masked_pages(data, names, **notes) if filename.lower().endswith(".pdf") else []
    if filename.lower().endswith(".pdf") and texts is not None:
        from app.core.document_text import pdf_pages
        try:
            texts.extend(pdf_pages(data))
        except Exception:
            pass  # 깨진 PDF는 글 추출 경로의 기존 오류 안내로 끝내요.
    return images

def finish(reading):
    """읽기 순서는 그대로 두고, 실제 대체 글이 있는 쪽에만 글 추출 안내를 남겨요."""
    texts = reading["texts"]
    if texts:
        fallback = set(reading["skipped"]) | {m["page"] for m in reading["marks"] if m["kind"] == "text_only"}
        if reading["text"] is None:
            fallback.update(range(1, len(texts) + 1))
        reading["unread"] = sorted(set(reading["unread"]) | {n for n in fallback if n and not texts[n-1].strip()})
        reading["marks"] = [m for m in reading["marks"] if m["kind"] != "text_only"] + [
            dict(page=n, kind="text_only", text="글자만 읽었어요") for n in sorted(fallback) if n and texts[n-1].strip()]
    reading["doubt"] = [dict(d, text=mask_sensitive(d["text"])) for d in reading["doubt"]]
    return reading

def masked_pages(data, names, *, skipped=None, unread=None, partial=None):
    skipped = [] if skipped is None else skipped
    unread = [] if unread is None else unread
    partial = [] if partial is None else partial
    total = 0
    try:
        with pdfplumber.open(BytesIO(data)) as pdf:
            total = len(pdf.pages)
            if total > MAX_DOCUMENT_IMAGE_PAGES or not config.settings.event_page_images:
                skipped.extend(range(1, len(pdf.pages) + 1))
                return []
            result = []
            for number, page in enumerate(pdf.pages, 1):
                if len(page.chars) < 20:
                    output = BytesIO()
                    page.to_image(resolution=200).original.convert("RGB").save(output, "JPEG", quality=95, subsampling=0)
                    result.append(output.getvalue())
                    continue
                # 읽는 순서로 이어 좌표를 보존해요. 단어·줄 사이에 떨어진 이름도 같은 이름 가림 함수가 찾아요.
                chars = [(letter, c) for w in page.extract_words(return_chars=True) for c in [*w["chars"], {"text": " "}] for letter in c["text"]]
                text = "".join(letter for letter, _ in chars)
                spans = []
                mask_child_names(text, names, spaced=True, replacement=lambda m: spans.append(m.span()) or "○○")
                spans += [m.span() for m in SENSITIVE.finditer(text)]
                boxes = [c for a, b in spans for _, c in chars[a:b] if "x0" in c]
                render = page.to_image(resolution=200)  # 낱말 2,497개에서 틀리거나 빠진 것이 110dpi 39개→200dpi 15개였어요.
                scale, draw = render.scale, ImageDraw.Draw(image := render.original.convert("RGB"))
                for box in boxes:
                    draw.rectangle(((box["x0"]-render.bbox[0]-3)*scale, (box["top"]-render.bbox[1]-3)*scale,
                                    (box["x1"]-render.bbox[0]+3)*scale, (box["bottom"]-render.bbox[1]+3)*scale), fill="white")
                try:
                    if not faces.real():
                        raise RuntimeError("face_detection_unavailable")
                    for x0, y0, x1, y1 in faces.boxes(image):
                        dx, dy = (x1-x0)*0.2, (y1-y0)*0.2
                        draw.rectangle((x0-dx, y0-dy, x1+dx, y1+dy), fill="white")
                except Exception as error:
                    log.info("page_images_face_fallback error_type=%s", type(error).__name__)
                    if any((p["x1"]-p["x0"])*(p["bottom"]-p["top"]) >= page.width*page.height/2 for p in page.images):
                        skipped.append(number)
                        continue
                    if page.images:
                        partial.append(number)
                    for box in page.images:
                        draw.rectangle(render._reproject_bbox((box["x0"], box["top"], box["x1"], box["bottom"])), fill="white")
                output = BytesIO()
                image.save(output, "JPEG", quality=95, subsampling=0)
                result.append(output.getvalue())
            return result
    except Exception as error:
        partial.clear()
        skipped[:] = range(1, total + 1)
        log.warning("page_images_failed error_type=%s", type(error).__name__)
        return []

def remove(doc):
    media.remove_files([f"_document_pages/{doc}.zip"])

def store(doc, data, names, *, result=None):
    try:
        remove(doc)
        skipped, unread, partial = [], [], []
        images = masked_pages(data, names, skipped=skipped, unread=unread, partial=partial) if result is None else result["images"]
        if result is not None:
            skipped, unread, partial = (result[key] for key in ("skipped", "unread", "partial"))
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            for n, image in zip((i for i in range(1, MAX_DOCUMENT_IMAGE_PAGES + 1) if i not in skipped), images):
                archive.writestr(f"{n}.jpg", image)
            archive.writestr("skipped.json", json.dumps(skipped))
            archive.writestr("unread.json", json.dumps(unread))
            archive.writestr("partial.json", json.dumps(partial))
            archive.writestr("read.json", json.dumps({k: result[k] for k in ("doubt", "marks")} if result else {}))
        media.save(output.getvalue(), {"extension": "zip"}, file_id=f"_document_pages/{doc}")
    except Exception as error:
        log.warning("page_images_store_failed error_type=%s", type(error).__name__)
        remove(doc)

def load(doc):
    if not config.settings.event_page_images:
        return []
    try:
        with ZipFile(media.path(f"_document_pages/{doc}.zip")) as archive:
            return [archive.read(name) for name in archive.namelist() if name.endswith(".jpg")]
    except Exception:
        return []  # 없는 그림이나 덜 써진 묶음은 모두 글로 읽어요


def missing(doc, *, kind="unread"):
    try:
        with ZipFile(media.path(f"_document_pages/{doc}.zip")) as archive:
            return json.loads(archive.read(f"{kind}.json"))
    except Exception:
        return []
