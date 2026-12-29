"""PDF의 가린 쪽만 MEDIA_DIR 안에 둬요. 공개 사진 행이나 주소는 만들지 않아요."""
from io import BytesIO
from zipfile import ZipFile
import logging
from PIL import ImageDraw
import pdfplumber
from app.core import config, media
from app.core.memory_rules import mask_child_names
from agents.guardrails.sensitive import SENSITIVE

log = logging.getLogger(__name__)


def masked_pages(data, names):
    try:
        with pdfplumber.open(BytesIO(data)) as pdf:
            if len(pdf.pages) > 6 or any(len(p.chars) < 20 for p in pdf.pages):
                log.info("page_images_skipped reason=page_count_or_scan")
                return []
            result = []
            for page in pdf.pages:
                if any((p["x1"]-p["x0"])*(p["bottom"]-p["top"]) >= page.width*page.height/2 for p in page.images):
                    log.info("page_images_skipped reason=background_image")
                    return []
                # 읽는 순서로 이어 좌표를 보존해요. 단어·줄 사이에 떨어진 이름도 같은 이름 가림 함수가 찾아요.
                chars = [c for w in page.extract_words(return_chars=True) for c in [*w["chars"], {"text": " "}]]
                text = "".join(c["text"] for c in chars)
                spans = []
                mask_child_names(text, names, spaced=True, replacement=lambda m: spans.append(m.span()) or "○○")
                spans += [m.span() for m in SENSITIVE.finditer(text)]
                boxes = list(page.images) + [c for a, b in spans for c in chars[a:b] if "x0" in c]
                image = page.to_image(resolution=110).original.convert("RGB")
                scale, draw = image.width/page.width, ImageDraw.Draw(image)
                for box in boxes:
                    draw.rectangle(((box["x0"]-page.bbox[0]-3)*scale, (box["top"]-page.bbox[1]-3)*scale,
                                    (box["x1"]-page.bbox[0]+3)*scale, (box["bottom"]-page.bbox[1]+3)*scale), fill="white")
                output = BytesIO()
                image.save(output, "JPEG", quality=95, subsampling=0)
                result.append(output.getvalue())
            return result
    except Exception as error:
        log.warning("page_images_failed error_type=%s", type(error).__name__)
        return []


def remove(doc):
    media.remove_files([f"_document_pages/{doc}.zip"])


def store(doc, data, names):
    try:
        remove(doc)
        if config.settings.event_page_images and (images := masked_pages(data, names)):
            output = BytesIO()
            with ZipFile(output, "w") as archive:
                for n, image in enumerate(images):
                    archive.writestr(f"{n}.jpg", image)
            media.save(output.getvalue(), {"extension": "zip"}, file_id=f"_document_pages/{doc}")
    except Exception as error:
        log.warning("page_images_store_failed error_type=%s", type(error).__name__)
        remove(doc)


def load(doc):
    if not config.settings.event_page_images:
        return []
    try:
        with ZipFile(media.path(f"_document_pages/{doc}.zip")) as archive:
            return [archive.read(name) for name in archive.namelist()]
    except Exception:
        return []  # 없는 그림이나 덜 써진 묶음은 모두 글로 읽어요
