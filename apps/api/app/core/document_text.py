"""자료 파일에서 글을 꺼낸다. 이후 조각 나누기·충돌 검사는 기존 적재 흐름을 쓴다.

표는 칸을 살려 마크다운 표로 꺼낸다. 칸 안 줄바꿈은 `<br>`, 칸 글의 `|`는 `\\|`로 적는다.
식단표·달력·원비표처럼 칸이 뜻인 자료를 글자만 이어 붙이면 어느 날·어느 줄 값인지 사람도 AI도 못 읽는다.
합친 칸은 처음 칸에만 글을 두고 나머지는 비운다(같은 값을 여러 칸에 되풀이하지 않는다).
"""

from io import BytesIO
import os
from pathlib import Path, PurePath
import re
import subprocess
import tempfile
import threading
from xml.etree import ElementTree
from zipfile import ZipFile

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
import pdfplumber

from app.core.constants import DOCUMENT_SIZE_MESSAGE, MAX_DOCUMENT_BYTES
from app.modules.documents.parsing import DocumentFormatError

SAVE_AS_MESSAGE = "한글에서 hwpx나 PDF로 저장해 올려 주세요"


def extract_text(filename: str, data: bytes) -> str:
    suffix = PurePath(filename).suffix.lower()
    if suffix in {".md", ".markdown", ".txt"}:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise DocumentFormatError("UTF-8 글 파일이 아니에요") from error
    if suffix == ".hwp" and not _command(suffix):
        raise DocumentFormatError(SAVE_AS_MESSAGE)
    if suffix not in {".pdf", ".docx", ".hwpx", ".hwp"}:
        raise DocumentFormatError("지금은 .md·.txt·.pdf·.docx·.hwpx 글 파일만 읽을 수 있어요")
    try:
        content = to_markdown(suffix, data)
    except DocumentFormatError:
        raise
    except Exception as error:  # 잘못된 컨테이너·PDF·XML도 기존 적재 오류로 표시한다.
        raise DocumentFormatError("자료를 읽지 못했어요.") from error
    if not content.strip():
        raise DocumentFormatError(SAVE_AS_MESSAGE)
    return content


def _command(suffix: str) -> list[str]:
    # 확장자별 명령(DOCUMENT_TEXT_COMMAND_HWP 등)이 먼저, 없으면 모든 형식에 쓰는 DOCUMENT_TEXT_COMMAND.
    return (os.getenv("DOCUMENT_TEXT_COMMAND_" + suffix.lstrip(".").upper())
            or os.getenv("DOCUMENT_TEXT_COMMAND", "")).split()


def to_markdown(suffix: str, data: bytes) -> str:
    """파일 한 개를 마크다운 글로. 글 뽑는 자리는 여기 하나다.
    '파일 경로를 받아 마크다운을 내놓는 명령'을 적어 두면(_command) 그 명령을 부르고, 없으면 아래 파이썬 판을 쓴다.
    .hwp는 명령이 있을 때만 받는다."""
    if command := _command(suffix):
        return _run(command, suffix, data)
    if suffix == ".pdf":
        return _pdf(data)
    with ZipFile(BytesIO(data)) as archive:
        if sum(info.file_size for info in archive.infolist()) > MAX_DOCUMENT_BYTES:
            raise DocumentFormatError(DOCUMENT_SIZE_MESSAGE)
        return _docx(data) if suffix == ".docx" else _hwpx(archive)


_ONE_AT_A_TIME = threading.Lock()  # 큰 파일이 여럿 와도 변환 명령은 한 번에 하나만 돈다.


def _run(command, suffix, data) -> str:
    with tempfile.TemporaryDirectory() as folder, _ONE_AT_A_TIME:
        path = Path(folder) / f"upload{suffix}"
        path.write_bytes(data)
        done = subprocess.run([*command, str(path)], capture_output=True, timeout=60, check=True, cwd=folder,
                              env={"PATH": os.environ.get("PATH", ""), "HOME": folder, "KORDOC_OFFLINE": "1"})
    return done.stdout.decode("utf-8")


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
        return grid[0][0].replace("\\|", "|").split("<br>")
    rows = [row + [""] * (width - len(row)) for row in grid]
    line = lambda cells: "| " + " | ".join(cells) + " |"  # noqa: E731
    return ["", line(rows[0]), line(["---"] * width), *(line(row) for row in rows[1:]), ""]


def _local(node) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _hwpx(archive) -> str:
    sections = [name for name in archive.namelist() if re.fullmatch(r"Contents/section\d+\.xml", name)]
    sections.sort(key=lambda name: int(re.search(r"\d+", name).group()))
    lines = []
    for name in sections:
        lines.extend(_hwpx_lines(ElementTree.fromstring(archive.read(name))))
    return "\n".join(lines).strip("\n")


def _hwpx_lines(parent, in_cell=False) -> list[str]:
    """문단(p)마다 글 한 줄. 문단 안에 걸린 표는 그 줄 뒤에 표로, 글 상자 같은 다른 개체 안의 문단은 줄로 둔다."""
    lines = []
    for paragraph in (node for node in parent if _local(node) == "p"):
        text, after = [], []
        for run in (node for node in paragraph if _local(node) == "run"):
            for child in run:
                tag = _local(child)
                if tag == "t":
                    text.append("".join(child.itertext()))
                elif tag == "tbl":
                    after.extend(_hwpx_table(child, in_cell))
                else:
                    for inner in (node for node in child.iter() if _local(node) == "subList"):
                        after.extend(_hwpx_lines(inner, in_cell))
        if "".join(text) or not after:  # 표만 걸린 빈 문단은 줄을 따로 두지 않는다.
            lines.append("".join(text))
        lines.extend(after)
    return lines


def _hwpx_table(table, in_cell) -> list[str]:
    cells = []
    for row_index, row in enumerate(node for node in table if _local(node) == "tr"):
        for col_index, cell in enumerate(node for node in row if _local(node) == "tc"):
            address = next((node for node in cell if _local(node) == "cellAddr"), None)
            at = ((int(address.get("rowAddr")), int(address.get("colAddr"))) if address is not None
                  else (row_index, col_index))
            body = next((node for node in cell if _local(node) == "subList"), None)
            cells.append((at, _hwpx_lines(body, True) if body is not None else []))
    if in_cell:  # 칸 안의 표는 줄마다 칸을 쉼표로 이어 칸 글에 넣는다.
        rows = {}
        for (row, _), lines in sorted(cells):
            rows.setdefault(row, []).append(" ".join(" ".join(lines).split()))
        return [", ".join(cell for cell in row if cell) for row in rows.values()]
    height = max((row for (row, _), _ in cells), default=-1) + 1
    width = max((col for (_, col), _ in cells), default=-1) + 1
    grid = [[""] * width for _ in range(height)]
    for (row, col), lines in cells:
        grid[row][col] = _cell(lines)
    return _table(grid)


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
        elif isinstance(block, Table):  # 칸 안의 표는 줄마다 칸을 쉼표로 잇는다.
            lines.extend(", ".join(c for c in (" ".join(x.text.split()) for x in _unique(r.cells)) if c)
                         for r in block.rows)
    return lines


def _unique(cells):
    seen = set()  # 칸 요소를 그대로 쥐고 있어야 같은 칸인지 바로 알 수 있다(id는 다시 쓰일 수 있다).
    for cell in cells:
        if cell._tc not in seen:
            seen.add(cell._tc)
            yield cell


def _docx_table(table) -> list[str]:
    # 합친 칸은 python-docx가 같은 칸을 여러 번 돌려준다. 처음 나온 자리에만 글을 둔다.
    seen, grid = set(), []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            cells.append("" if cell._tc in seen else _cell(_docx_cell_lines(cell)))
            seen.add(cell._tc)
        grid.append(cells)
    return _table(grid)


def _pdf(data) -> str:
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
    return "\n".join(pages)
