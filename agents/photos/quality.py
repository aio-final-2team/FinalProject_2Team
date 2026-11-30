"""흐림 점수·비슷한 사진 묶기·얼굴 가리기. 모두 Pillow만 써요."""

from io import BytesIO
from math import ceil, floor

import numpy as np
from PIL import Image, ImageFilter, ImageStat

BLUR_THRESHOLD = 130
SIMILAR_DISTANCE = 6


def blur_score(image_bytes):
    image = Image.open(BytesIO(image_bytes)).convert("L")
    image.thumbnail((640, 640))
    edges = image.filter(ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], 1, 128))
    return ImageStat.Stat(edges).var[0]


def is_blurry(image_bytes):
    return blur_score(image_bytes) < BLUR_THRESHOLD


def dhash(image_bytes):
    pixels = np.asarray(Image.open(BytesIO(image_bytes)).convert("L").resize((9, 8), Image.Resampling.LANCZOS))
    return int.from_bytes(np.packbits(pixels[:, 1:] > pixels[:, :-1]).tobytes(), "big")


def similar_groups(images):
    """사진 순서의 묶음을 돌려줘요. A~B, B~C가 비슷하면 같은 묶음이에요."""
    hashes, groups = [dhash(image) for image in images], []
    for index, value in enumerate(hashes):
        touching = [group for group in groups if any((value ^ hashes[j]).bit_count() <= SIMILAR_DISTANCE for j in group)]
        merged = [index] + [j for group in touching for j in group]
        groups = [group for group in groups if group not in touching] + [sorted(merged)]
    return sorted(groups, key=lambda group: group[0])


def mask_faces(image_bytes, boxes):
    image = Image.open(BytesIO(image_bytes)).convert("RGB")
    for x1, y1, x2, y2 in boxes:
        pad = max(x2 - x1, y2 - y1) * 0.15
        box = (max(0, floor(x1 - pad)), max(0, floor(y1 - pad)),
               min(image.width, ceil(x2 + pad)), min(image.height, ceil(y2 + pad)))
        if box[2] > box[0] and box[3] > box[1]:
            image.paste(image.crop(box).filter(ImageFilter.GaussianBlur(max(12, pad))), box)
    output = BytesIO()
    image.save(output, "JPEG", quality=90)
    return output.getvalue()
