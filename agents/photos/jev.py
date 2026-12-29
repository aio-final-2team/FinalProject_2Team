import asyncio
from io import BytesIO
import json
import logging
import os
from time import monotonic
from uuid import uuid4

import httpx
from PIL import Image, ImageOps

from agents.llm import model_call
from agents.photos.quality import BLUR_THRESHOLD

MODEL = "jev-1.14.0"


def _jpeg(data):
    with Image.open(BytesIO(data)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        scale = min(1568 / max(image.size), max(1, 280 / min(image.size)))
        size = tuple(max(1, round(side * scale)) for side in image.size)
        if size != image.size:
            image = image.resize(size, Image.Resampling.LANCZOS)
        image = ImageOps.pad(image, (max(280, image.width), max(280, image.height)), color="white")
        clean = Image.new("RGB", image.size)
        clean.paste(image)
        output = BytesIO()
        clean.save(output, format="JPEG", quality=90)
        return output.getvalue()


async def _ask(jpeg, key, *, questions=None):
    images = [jpeg] if isinstance(jpeg, bytes) else jpeg
    refs = [str(uuid4()) for _ in images]
    ref = refs[0]
    question = {"type": "noul", "instructions": "흐리거나 흔들려서 아이 얼굴이나 활동을 알아보기 어려운 사진인가?"}
    payload = {"state": {"photo": ref} if questions is None else {"pages": refs}, "model": MODEL,
               "questions": {"answer": question} if questions is None else questions,
               "assets": {r: {"type": "image", "part": r} for r in refs}}
    files = {"request": (None, json.dumps(payload), "application/json"),
             **{r: ("image.jpg", data, "image/jpeg") for r, data in zip(refs, images)}}
    headers = {"Authorization": f"Bearer {key}", "TypeSafe-Danger-Zone-Images": "true"}
    async with asyncio.timeout(3), httpx.AsyncClient(timeout=3) as client:
        response = await client.post("https://api.typesafe.ai/v1/systemone", headers=headers, files=files)
        response.raise_for_status()
        answers = response.json()["answers"]
        wanted = {"answer"} if questions is None else questions
        values = {k: a["noul"] for k, a in answers.items() if k in wanted and a["type"] == "noul"}
        if any(type(v) not in (int, float) or not 0 <= v <= 1 for v in values.values()):
            raise ValueError
        values |= {k: b for k, a in answers.items() if k in wanted and a["type"] == "box"
                   and isinstance(b := a.get("box"), dict) and set(b) == {"top", "bottom", "left", "right"}
                   and all(type(v) in (int, float) and 0 <= v <= 1 for v in b.values())
                   and b["top"] < b["bottom"] and b["left"] < b["right"]}
        return values["answer"] if questions is None else values


def blur_probability(data):
    key = os.getenv("TYPESAFE_API_KEY", "").strip()
    if not key:
        return None
    start = monotonic()
    try:
        jpeg = _jpeg(data)
        with model_call(MODEL, "PHOTO"):
            return asyncio.run(_ask(jpeg, key))
    except Exception as error:
        logging.getLogger(__name__).warning("Jev %s %.3fs", type(error).__name__, monotonic() - start)
        return None


def photo_status(data, score, *, allow_jev=True):
    if score < BLUR_THRESHOLD:
        return "blurry"
    probability = blur_probability(data) if allow_jev else None
    return "blurry" if probability is not None and probability >= 0.5 else "ready"


def probabilities(images, questions):
    if not (key := os.getenv("TYPESAFE_API_KEY", "").strip()):
        return {}
    try:
        with model_call(MODEL, "DOCUMENT"):
            return asyncio.run(_ask([_jpeg(image) for image in images], key, questions={str(k): q if isinstance(q, dict) else {"type": "noul", "instructions": q}
                                                          for k, q in questions.items()}))
    except Exception as error:
        logging.getLogger(__name__).warning("Jev document %s", type(error).__name__)
        return {}
