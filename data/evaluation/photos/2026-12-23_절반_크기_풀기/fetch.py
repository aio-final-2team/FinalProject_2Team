"""photos.json에 적힌 NASA 공개 사진을 받아요. 사진은 저장소에 넣지 않아요.

  python fetch.py <받을 폴더>
긴 변이 4032픽셀보다 크면 휴대폰 사진 크기인 4032로 줄이고, 키우지는 않아요."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote
from urllib.request import urlopen

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None
OUT = Path(sys.argv[1])  # measure.py도 첫 인자가 사진 폴더예요
IDS = json.loads((Path(__file__).parent / "photos.json").read_text())


def name(nasa_id):
    return re.sub(r"\W", "_", nasa_id) + ".jpg"


def pull(nasa_id):
    if (OUT / name(nasa_id)).exists():
        return
    files = json.load(urlopen(f"https://images-assets.nasa.gov/image/{quote(nasa_id)}/collection.json", timeout=60))
    original = next(f for f in files if re.search(r"~orig\.jpe?g$", f, re.I))
    raw = urlopen(quote(original.replace("http:", "https:"), safe=":/~"), timeout=120).read()
    image = ImageOps.exif_transpose(Image.open(BytesIO(raw))).convert("RGB")
    image.thumbnail((4032, 4032), Image.Resampling.LANCZOS)
    part = OUT / (name(nasa_id) + ".part")
    image.save(part, "JPEG", quality=92)
    part.rename(OUT / name(nasa_id))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(pull, IDS))
    print(len(list(OUT.glob("*.jpg"))), "장")
