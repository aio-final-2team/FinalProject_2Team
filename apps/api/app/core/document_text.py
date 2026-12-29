"""자료 파일에서 글을 꺼낸다. 이후 조각 나누기·충돌 검사는 기존 적재 흐름을 쓴다.

표는 칸을 살려 마크다운 표로 꺼낸다. 칸 안 줄바꿈은 `<br>`, 칸 글의 `|`는 `\\|`로 적는다.
식단표·달력·원비표처럼 칸이 뜻인 자료를 글자만 이어 붙이면 어느 날·어느 줄 값인지 사람도 AI도 못 읽는다.
합친 칸은 처음 칸에만 글을 두고 나머지는 비운다(같은 값을 여러 칸에 되풀이하지 않는다).
칸 안에 든 표도 빈칸까지 남겨 한 행을 한 줄(`\\| 월 \\| \\| 수 \\|`)로 둔다. 빈칸을 버리면 어느 요일 값인지 사라진다.
"""

from io import BytesIO
from itertools import groupby
from pathlib import PurePath
import re
from xml.etree import ElementTree
from zipfile import ZipFile

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
import pdfplumber
from PIL import Image, ImageOps

from app.core.constants import DOCUMENT_SIZE_MESSAGE, MAX_DOCUMENT_BYTES, MAX_DOCUMENT_IMAGE_PAGES
from app.modules.documents.parsing import DocumentFormatError

SAVE_AS_MESSAGE = "한글에서 hwpx나 PDF로 저장해 올려 주세요"
MAX_TABLE_CELLS = 100_000
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
UNREAD_DOCUMENT = "서류를 읽지 못했어요. 글씨가 또렷하게 보이게 다시 올려 주세요."


def document_image(data):
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError("document_image_format")
            image.load()
            return ImageOps.exif_transpose(image).convert("RGB")
    except Exception as error:
        raise DocumentFormatError(UNREAD_DOCUMENT) from error


def extract_text(filename: str, data: bytes) -> str:
    suffix = PurePath(filename).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        document_image(data).close()
        return ""
    if suffix in {".md", ".markdown", ".txt"}:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise DocumentFormatError("UTF-8 글 파일이 아니에요") from error
    if suffix not in {".pdf", ".docx", ".hwpx", ".hwp"}:
        raise DocumentFormatError("PDF·한글·워드·글 파일이나 찍은 서류를 올릴 수 있어요")
    try:
        content = to_markdown(suffix, data)
    except DocumentFormatError:
        raise
    except Exception as error:  # 잘못된 컨테이너·PDF·XML도 기존 적재 오류로 표시한다.
        raise DocumentFormatError("자료를 읽지 못했어요.") from error
    if not content.strip():
        raise DocumentFormatError(UNREAD_DOCUMENT if suffix == ".pdf" else SAVE_AS_MESSAGE)
    return content


def to_markdown(suffix: str, data: bytes) -> str:
    """파일 한 개를 마크다운 글로. 글 뽑는 자리는 여기 하나다(형식을 더할 때도 여기에 더한다)."""
    if suffix == ".pdf":
        return _pdf(data)
    if suffix == ".hwp":
        from app.core.hwp_text import hwp_to_markdown  # hwp_text가 이 파일의 칸 함수를 쓰므로 여기서 부른다.
        return hwp_to_markdown(data)
    with ZipFile(BytesIO(data)) as archive:
        if sum(info.file_size for info in archive.infolist()) > MAX_DOCUMENT_BYTES:
            raise DocumentFormatError(DOCUMENT_SIZE_MESSAGE)
        return _docx(data) if suffix == ".docx" else _hwpx(archive)


def _cell(lines) -> str:
    parts = (" ".join(part.split()) for line in lines for part in line.splitlines())
    return "<br>".join(part for part in parts if part).replace("|", "\\|")


def _table(grid) -> list[str]:
    """칸 글 2차원 목록을 마크다운 표 줄로. 칸이 하나뿐인 표(글 상자)는 글 줄로 둔다."""
    grid = [row for row in grid if any(cell for cell in row)]
    width = max((len(row) for row in grid), default=0)
    if not grid or width == 0:
        return []
    if width == 1 and len(grid) == 1:
        return _box(grid[0][0])
    rows = [row + [""] * (width - len(row)) for row in grid]
    line = lambda cells: "| " + " | ".join(cells) + " |"  # noqa: E731
    return ["", line(rows[0]), line(["---"] * width), *(line(row) for row in rows[1:]), ""]


def _box(cell) -> list[str]:
    """글 상자 하나를 글 줄로. 상자 안에 든 표는 여기서 바깥 표가 된다."""
    result = []
    for inner, lines in groupby(cell.split("<br>"), key=lambda line: line.startswith("\\| ") and line.endswith(" \\|")):
        lines = [line.replace("\\|", "|") for line in lines]
        result += ["", lines[0], "| " + " | ".join(["---"] * (lines[0].count("|") - 1)) + " |", *lines[1:], ""] if inner else lines
    return result


def _local(node) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _hwpx(archive) -> str:
    sections = [name for name in archive.namelist() if re.fullmatch(r"Contents/section\d+\.xml", name)]
    sections.sort(key=lambda name: int(re.search(r"\d+", name).group()))
    lines = []
    for name in sections:
        lines.extend(_hwpx_lines(ElementTree.fromstring(archive.read(name))))
    return "\n".join(lines).strip("\n")


_HWPX_SPACING = {"lineBreak": "\n", "tab": "\t", "nbSpace": " ", "fwSpace": " "}


def _hwpx_text(node) -> str:
    """글자 사이에 낀 줄바꿈·탭·빈칸 요소도 글로 읽는다. 버리면 앞뒤 낱말이 붙는다."""
    parts = [node.text or ""]
    for child in node:
        parts += [_HWPX_SPACING.get(_local(child)) or _hwpx_text(child), child.tail or ""]
    return "".join(parts)


def _outer_lists(node):
    """개체 안의 글 묶음(subList) 가운데 가장 바깥 것만. 그 안의 묶음은 _hwpx_lines가 내려가며 읽는다."""
    for child in node:
        if _local(child) == "subList":
            yield child
        else:
            yield from _outer_lists(child)


def _hwpx_lines(parent, aside=None) -> list[str]:
    """문단(p)마다 글 한 줄. 문단 안에 걸린 표는 그 줄 뒤에 표로, 글 상자 같은 다른 개체 안의 문단은 줄로 둔다.
    aside는 표 안에서만 있는 목록이다. 칸에 걸린 머리말·꼬리말은 칸 글이 아니라서 여기 모아 표 뒤에 둔다."""
    lines = []
    for paragraph in (node for node in parent if _local(node) == "p"):
        text, after = [], []
        for run in (node for node in paragraph if _local(node) == "run"):
            for child in run:
                tag = _local(child)
                if tag == "t":
                    text.append(_hwpx_text(child))
                elif tag == "tbl":
                    after.extend(_hwpx_table(child, aside))
                else:
                    running = aside is not None and any(_local(node) in {"header", "footer"} for node in child)
                    for inner in _outer_lists(child):
                        (aside if running else after).extend(_hwpx_lines(inner, None if running else aside))
        if "".join(text) or not after:  # 표만 걸린 빈 문단은 줄을 따로 두지 않는다.
            lines.append("".join(text))
        lines.extend(after)
    return lines


def _hwpx_table(table, aside) -> list[str]:
    cells, below = [], [] if aside is None else aside
    for row_index, row in enumerate(node for node in table if _local(node) == "tr"):
        for col_index, cell in enumerate(node for node in row if _local(node) == "tc"):
            address = next((node for node in cell if _local(node) == "cellAddr"), None)
            at = ((int(address.get("rowAddr")), int(address.get("colAddr"))) if address is not None
                  else (row_index, col_index))
            body = next((node for node in cell if _local(node) == "subList"), None)
            cells.append((at, _hwpx_lines(body, below) if body is not None else []))
    return _place_cells(cells, aside is not None) + (below if aside is None else [])


def _place_cells(cells, in_cell) -> list[str]:
    """((행, 열), 글 줄 목록)들을 제자리에 놓는다. .hwpx와 .hwp가 같이 쓴다."""
    height = max((row for (row, _), _ in cells), default=-1) + 1
    width = max((col for (_, col), _ in cells), default=-1) + 1
    if height * width > MAX_TABLE_CELLS:  # 칸 주소는 파일에 적힌 값이라 망가진 파일은 터무니없이 클 수 있다.
        raise DocumentFormatError(DOCUMENT_SIZE_MESSAGE)
    grid = [[""] * width for _ in range(height)]
    for (row, col), lines in cells:
        grid[row][col] = _flat(lines) if in_cell else _cell(lines)
    return _inner_table(grid) if in_cell else _table(grid)


def _flat(lines) -> str:
    """칸 안에 든 표의 칸 글. 행이 한 줄이라 줄바꿈은 빈칸으로 잇고, 칸을 나누는 `|`와 헷갈리지 않게 글 속의 것은 바꿔 적는다."""
    return " ".join(" ".join(lines).split()).replace("|", "｜")


def _inner_table(grid) -> list[str]:
    grid = [row for row in grid if any(row)]
    if max((len(row) for row in grid), default=0) == 1:
        return [row[0] for row in grid]
    return ["| " + " | ".join(row) + " |" for row in grid]


def _docx(data) -> str:
    lines = []
    for block in Document(BytesIO(data)).iter_inner_content():
        if isinstance(block, Paragraph):
            lines.append(block.text)
        else:
            lines.extend(_docx_table(block))
    return "\n".join(lines)


def _docx_cell_lines(cell) -> list[str]:
    lines = []
    for block in cell.iter_inner_content():
        if isinstance(block, Paragraph):
            lines.append(block.text)
        elif isinstance(block, Table):
            lines.extend(_inner_table(_docx_grid(block, _flat)))
    return lines


def _docx_grid(table, write) -> list[list[str]]:
    # 합친 칸은 python-docx가 같은 칸을 여러 번 돌려준다. 처음 나온 자리에만 글을 둔다.
    seen, grid = set(), []  # 칸 요소를 그대로 쥐고 있어야 같은 칸인지 바로 알 수 있다(id는 다시 쓰일 수 있다).
    for row in table.rows:
        cells = []
        for cell in row.cells:
            cells.append("" if cell._tc in seen else write(_docx_cell_lines(cell)))
            seen.add(cell._tc)
        grid.append(cells)
    return grid


def _docx_table(table) -> list[str]:
    return _table(_docx_grid(table, _cell))


def _pdf(data) -> str:
    pages = pdf_pages(data)
    if len(pages) > MAX_DOCUMENT_IMAGE_PAGES and not any(page.strip() for page in pages):
        raise DocumentFormatError(f"스캔한 서류는 한 번에 {MAX_DOCUMENT_IMAGE_PAGES}쪽까지 읽어요. 나눠서 올려 주세요.")
    return "\n".join(pages)


def pdf_pages(data) -> list[str]:
    """쪽마다 선으로 그은 표는 칸대로, 그 밖의 글은 줄대로 위에서 아래 순서로 둔다."""
    pages = []
    with pdfplumber.open(BytesIO(data)) as pdf:
        for page in pdf.pages:
            tables = [table for table in page.find_tables() if table.cells]
            boxes = [table.bbox for table in tables]
            outside = page.filter(lambda obj: not any(
                box[0] <= (obj["x0"] + obj["x1"]) / 2 <= box[2] and box[1] <= (obj["top"] + obj["bottom"]) / 2 <= box[3]
                for box in boxes) if "x0" in obj and "top" in obj else True)
            blocks = [(line["top"], [line["text"]]) for line in outside.extract_text_lines()]
            for table in tables:
                grid = [[_cell((value or "").splitlines()) for value in row] for row in table.extract()]
                blocks.append((table.bbox[1], _table(grid)))
            pages.append("\n".join(line for _, lines in sorted(blocks, key=lambda block: block[0]) for line in lines))
    return pages
