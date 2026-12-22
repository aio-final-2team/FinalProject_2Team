"""Pillow로 흐림 점수를 재고 비슷한 사진을 묶어요."""

from functools import cached_property
from io import BytesIO

import numpy as np
from PIL import Image, ImageFilter, ImageStat

from agents.photos import audit

BLUR_THRESHOLD = 130
SIMILAR_DISTANCE = 6


class Photo(bytes):
    """한 번 푼 그림을 들고 있는 사진이에요. 흐림 점수와 얼굴 찾기가 같이 써서 큰 사진을 두 번 풀지 않아요."""

    pixels = None  # 얼굴 모델이 받는 배열(파랑·초록·빨강 순서, 바로 세운 방향). faces.decode가 채워요.
    times = 1  # 원본이 pixels보다 몇 배 큰지. 찾은 얼굴 자리를 원본 좌표로 돌려놓을 때 써요.

    @cached_property
    def image(self):
        return Image.open(BytesIO(self))


def opened(image_bytes):
    return image_bytes.image if isinstance(image_bytes, Photo) else Image.open(BytesIO(image_bytes))


def blur_score(image_bytes):
    image = opened(image_bytes).convert("L")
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
    return audit.Groups(sorted(groups, key=lambda group: group[0]), hashes)
