"""P가 놓친 얼굴을 비교한다. 원본 폴더도 주면 방향·변형 대조표를 함께 만든다."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from agents.photos.faces import FIXTURE_DIR
from measure import HERE, evaluate, load

EXAMPLES = ("C4-01", "C4-07", "SEED-HANEUL")
ANGLES = ("front", "left90", "right90", "left45", "right45", "down", "up",
          "left45down", "right45down", "left45up", "right45up")
VARIANTS = ("var_front_dim", "var_left45_window", "var_right45_far", "var_down_table", "var_front_far")


def font(size):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def front(key):
    return FIXTURE_DIR / "faces" / f"{key}_front.jpg"


def save(sheet, name):
    sheet.save(HERE / name, quality=88, optimize=True)
    print("[TEST]", name, sheet.size)


def comparison(folder, columns, name):
    sheet = Image.new("RGB", (160 * len(columns), 32 + 3 * 192), "#162333")
    draw = ImageDraw.Draw(sheet)
    for j, view in enumerate(columns):
        x = j * 160
        draw.text((x + 80, 16), view.removeprefix("var_"), font=font(16), fill="white", anchor="mm")
        for i, key in enumerate(EXAMPLES):
            y = 32 + i * 192
            path = front(key) if view == "front" else folder / key / f"{view}.png"
            with Image.open(path) as image:
                sheet.paste(ImageOps.pad(image.convert("RGB"), (160, 160), color="#162333"), (x, y))
            if j == 0:
                draw.text((8, y + 166), key, font=font(15), fill="white")
    save(sheet, name)


def missed():
    data, galleries, _, _ = load()
    misses = evaluate(data, "P", galleries["P"])
    sheet = Image.new("RGB", (1600, 248 * ((len(misses) + 3) // 4)), "#d6dee6")
    for i, (file, key, face, probability, top, _) in enumerate(misses):
        tile = Image.new("RGB", (396, 244), "white")
        x0, y0, x1, y1 = map(int, face.box)
        pad = int(max(x1 - x0, y1 - y0) * 0.4)
        with Image.open(FIXTURE_DIR / file) as image:
            box = (max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, image.width), min(y1 + pad, image.height))
            tile.paste(ImageOps.pad(image.crop(box).convert("RGB"), (196, 196)), (0, 0))
        with Image.open(front(key)) as image:
            tile.paste(ImageOps.pad(image.convert("RGB"), (196, 196)), (200, 0))
        draw = ImageDraw.Draw(tile)
        draw.text((6, 199), f"{Path(file).stem}   {x1 - x0}px", font=font(16), fill="#34495e")
        draw.text((6, 221), f"{key}  {probability:.2f}    #1  {top}", font=font(16),
                  fill="#126354" if key == top else "#a03718")
        sheet.paste(tile, (400 * (i % 4), 248 * (i // 4)))
    save(sheet, "miss_sheet.jpg")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    folder = parser.parse_args().folder
    if folder:
        comparison(folder, ANGLES, "sheet_angles.jpg")
        comparison(folder, VARIANTS, "sheet_variants.jpg")
    missed()
