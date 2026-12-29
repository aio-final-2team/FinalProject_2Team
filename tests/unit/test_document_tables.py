"""[제안] 표가 든 자료는 칸을 살린 마크다운 표로 꺼내요. 달력 식단표처럼 칸이 뜻인 자료를 글자만 이어 붙이면 어느 날 값인지 못 읽어요."""

from io import BytesIO

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.core.constants import DOCUMENT_SIZE_MESSAGE
from app.core.document_text import extract_text
from app.modules.documents.parsing import DocumentFormatError
from tests.document_formats import archive_bytes


def hwpx(cells, width):
    # cells: (행, 열, 글 줄 목록, 합친 열 수). 한글이 저장하는 표 모양(tbl > tr > tc > cellAddr·cellSpan·subList > p)
    rows = {}
    for row, col, lines, span in cells:
        paragraphs = "".join(f"<hp:p><hp:run><hp:t>{line}</hp:t></hp:run></hp:p>" for line in lines)
        rows.setdefault(row, []).append(
            f'<hp:tc><hp:subList>{paragraphs}</hp:subList><hp:cellAddr colAddr="{col}" rowAddr="{row}"/>'
            f'<hp:cellSpan colSpan="{span}" rowSpan="1"/></hp:tc>')
    table = "".join(f"<hp:tr>{''.join(tcs)}</hp:tr>" for _, tcs in sorted(rows.items()))
    body = (f'<hp:p><hp:run><hp:t>[TEST] 2026-10 식단표</hp:t></hp:run></hp:p>'
            f'<hp:p><hp:run><hp:tbl colCnt="{width}">{table}</hp:tbl></hp:run></hp:p>'
            f'<hp:p><hp:run><hp:t>[TEST] 표 뒤 안내</hp:t></hp:run></hp:p>')
    return archive_bytes({"Contents/section0.xml":
                          f'<hs:sec xmlns:hs="urn:section" xmlns:hp="urn:paragraph">{body}</hs:sec>'})


def test_hwpx_calendar_keeps_columns_and_cell_lines():
    data = hwpx([(0, 0, ["월"], 1), (0, 1, ["화"], 1), (0, 2, ["수"], 1),
                 (1, 0, ["5", "개천절 대체공휴일"], 2), (1, 2, ["7", "수수밥", "청국장(5.6)"], 1)], 3)
    assert extract_text("[TEST] 식단.hwpx", data).splitlines() == [
        "[TEST] 2026-10 식단표", "", "| 월 | 화 | 수 |", "| --- | --- | --- |",
        "| 5<br>개천절 대체공휴일 |  | 7<br>수수밥<br>청국장(5.6) |", "", "[TEST] 표 뒤 안내"]


def test_docx_table_in_a_cell_keeps_its_empty_days():
    document = Document()
    outer = document.add_table(rows=1, cols=2)
    outer.cell(0, 0).text = "[TEST] 12월"
    days = outer.cell(0, 1).add_table(rows=2, cols=3)
    for (row, col), name in {(0, 0): "월", (0, 1): "화", (0, 2): "수", (1, 2): "눈썰매|체험"}.items():
        days.cell(row, col).text = name
    output = BytesIO()
    document.save(output)
    assert "\\| 월 \\| 화 \\| 수 \\|<br>\\| \\| \\| 눈썰매｜체험 \\|" in extract_text("[TEST] 달력.docx", output.getvalue())


def test_docx_merged_cell_written_once_and_pipe_escaped():
    doc = Document()
    doc.add_paragraph("[TEST] 원비 안내")
    table = doc.add_table(rows=3, cols=3)
    for col, name in enumerate(("반", "월", "비고")):
        table.cell(0, col).text = name
    table.cell(1, 0).text = "별빛반"
    table.cell(1, 1).text = "120,000원\n교재비 포함"
    table.cell(1, 2).text = "A|B"
    merged = table.cell(2, 0).merge(table.cell(2, 2))
    merged.text = "차량비는 따로"
    output = BytesIO()
    doc.save(output)
    assert extract_text("[TEST] 원비.docx", output.getvalue()).splitlines() == [
        "[TEST] 원비 안내", "", "| 반 | 월 | 비고 |", "| --- | --- | --- |",
        "| 별빛반 | 120,000원<br>교재비 포함 | A\\|B |", "| 차량비는 따로 |  |  |"]


def test_pdf_ruled_table_keeps_columns():
    # 선으로 그은 2×3 표. 위 줄은 요일, 아래 줄은 날짜와 음식.
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({
        NameObject("/F1"): writer._add_object(font)})})
    lines = [f"{x} 40 m {x} 160 l S" for x in (20, 110, 200, 290)] + [f"20 {y} m 290 {y} l S" for y in (40, 130, 160)]
    texts = [(25, 140, "Mon"), (115, 140, "Tue"), (205, 140, "Wed"),
             (25, 110, "5"), (25, 95, "holiday"), (115, 110, "6"), (115, 95, "rice"), (115, 80, "soup")]
    words = " ".join(f"BT /F1 10 Tf {x} {y} Td ({word}) Tj ET" for x, y, word in texts)
    stream = DecodedStreamObject()
    stream.set_data(("0.5 w " + " ".join(lines) + " " + words).encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    text = extract_text("[TEST] menu.pdf", output.getvalue())
    assert "| Mon | Tue | Wed |" in text.splitlines()
    assert "| 5<br>holiday | 6<br>rice<br>soup |  |" in text.splitlines()



def section(body):
    return archive_bytes({"Contents/section0.xml":
                          f'<hs:sec xmlns:hs="urn:section" xmlns:hp="urn:paragraph">{body}</hs:sec>'})


def cell(row, col, inner):
    return (f'<hp:tc><hp:subList>{inner}</hp:subList><hp:cellAddr colAddr="{col}" rowAddr="{row}"/>'
            f'<hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>')


def test_hwpx_line_break_and_tab_inside_text_keep_words_apart():
    # 한글은 칸 안 강제 줄바꿈·탭을 글자(t) 안의 요소로 저장한다. 버리면 "수수밥청국장"처럼 붙는다.
    inner = "<hp:p><hp:run><hp:t>수수밥<hp:lineBreak/>청국장<hp:tab/>(5.6)</hp:t></hp:run></hp:p>"
    table = f'<hp:tbl><hp:tr>{cell(0, 0, "<hp:p><hp:run><hp:t>목</hp:t></hp:run></hp:p>")}{cell(0, 1, "<hp:p><hp:run><hp:t>금</hp:t></hp:run></hp:p>")}</hp:tr>' \
            f'<hp:tr>{cell(1, 0, inner)}{cell(1, 1, "<hp:p><hp:run><hp:t>쌀밥</hp:t></hp:run></hp:p>")}</hp:tr></hp:tbl>'
    data = section(f"<hp:p><hp:run><hp:t>[TEST] 오전<hp:tab/>안내</hp:t></hp:run></hp:p><hp:p><hp:run>{table}</hp:run></hp:p>")
    assert extract_text("[TEST] 식단.hwpx", data).splitlines() == [
        "[TEST] 오전\t안내", "", "| 목 | 금 |", "| --- | --- |", "| 수수밥<br>청국장 (5.6) | 쌀밥 |"]


def test_hwpx_table_inside_text_box_is_written_once():
    table = (f'<hp:tbl><hp:tr>{cell(0, 0, "<hp:p><hp:run><hp:t>반</hp:t></hp:run></hp:p>")}'
             f'{cell(0, 1, "<hp:p><hp:run><hp:t>시각</hp:t></hp:run></hp:p>")}</hp:tr>'
             f'<hp:tr>{cell(1, 0, "<hp:p><hp:run><hp:t>별빛반</hp:t></hp:run></hp:p>")}'
             f'{cell(1, 1, "<hp:p><hp:run><hp:t>8:50</hp:t></hp:run></hp:p>")}</hp:tr></hp:tbl>')
    box = f"<hp:rect><hp:drawText><hp:subList><hp:p><hp:run>{table}</hp:run></hp:p></hp:subList></hp:drawText></hp:rect>"
    text = extract_text("[TEST] 버스.hwpx", section(f"<hp:p><hp:run><hp:t>[TEST] 등원 버스</hp:t>{box}</hp:run></hp:p>"))
    assert text.count("별빛반") == 1 and "| 별빛반 | 8:50 |" in text


def test_hwpx_footer_hung_on_a_cell_goes_after_the_table():
    # 쪽마다 찍는 꼬리말이 표 칸 안 문단에 걸려 저장된 파일이 있다(공개 식단표). 칸 글이 아니라 표 뒤 글이다.
    footer = "<hp:ctrl><hp:footer><hp:subList><hp:p><hp:run><hp:t>[TEST] 원 이름 꼬리말</hp:t></hp:run></hp:p></hp:subList></hp:footer></hp:ctrl>"
    first = f"<hp:p><hp:run>{footer}<hp:t>월</hp:t></hp:run></hp:p>"
    table = f'<hp:tbl><hp:tr>{cell(0, 0, first)}{cell(0, 1, "<hp:p><hp:run><hp:t>화</hp:t></hp:run></hp:p>")}</hp:tr></hp:tbl>'
    lines = extract_text("[TEST] 식단.hwpx", section(f"<hp:p><hp:run>{table}</hp:run></hp:p>")).splitlines()
    assert lines[:3] == ["| 월 | 화 |", "| --- | --- |", ""] and "[TEST] 원 이름 꼬리말" in lines[3:]


def test_hwpx_absurd_cell_address_is_refused():
    table = f'<hp:tbl><hp:tr>{cell(0, 0, "<hp:p><hp:run><hp:t>a</hp:t></hp:run></hp:p>")}{cell(99999, 99999, "<hp:p><hp:run><hp:t>b</hp:t></hp:run></hp:p>")}</hp:tr></hp:tbl>'
    try:
        extract_text("[TEST] 깨진.hwpx", section(f"<hp:p><hp:run>{table}</hp:run></hp:p>"))
    except DocumentFormatError as error:
        assert str(error) == DOCUMENT_SIZE_MESSAGE
    else:
        raise AssertionError("터무니없는 칸 주소는 막아야 해요")
