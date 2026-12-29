"""[제안] .hwp도 .hwpx와 같은 모양으로 표 칸을 살려 읽고, 못 읽는 까닭(암호·깨짐·너무 큼·글 없음)은 서로 다르게 알려요."""

import struct
import zlib

import pytest

from app.core.constants import DOCUMENT_SIZE_MESSAGE, MAX_DOCUMENT_BYTES
from app.core.document_text import SAVE_AS_MESSAGE, extract_text
from app.core.hwp_text import BROKEN_MESSAGE, LOCKED_MESSAGE, _aes_decrypt
from app.modules.documents.parsing import DocumentFormatError

COMPRESSED, PASSWORD = 1, 2


def ole(streams):
    """{(폴더, 이름): 바이트}를 OLE 묶음으로. 작은 조각 저장을 피하려고 모두 4096바이트를 넘긴다."""
    names = [("Root Entry", 5, None, b"")]
    for folder in dict.fromkeys(folder for folder, _ in streams if folder):
        names.append((folder, 1, None, b""))
    names += [(name, 2, folder, body) for (folder, name), body in streams.items()]
    children = {}
    for index, (_, _, folder, _) in enumerate(names[1:], 1):
        parent = next(i for i, entry in enumerate(names) if entry[0] == folder) if folder else 0
        children.setdefault(parent, []).append(index)
    sectors, table, entries, none = [], [], [], 0xFFFFFFFF
    for index, (name, kind, _, body) in enumerate(names):
        start, size = 0xFFFFFFFE, len(body)
        if kind == 2:
            count = -(-size // 512)
            start = len(sectors)
            sectors += [body[i * 512:i * 512 + 512].ljust(512, b"\0") for i in range(count)]
            table += [*range(start + 1, start + count), 0xFFFFFFFE]
        siblings = next((group for group in children.values() if index in group), [index])
        after = siblings[siblings.index(index) + 1:]
        entries.append(name.encode("utf-16-le").ljust(64, b"\0") + struct.pack(
            "<HBBIII36xIQ", len(name) * 2 + 2, kind, 1, none, after[0] if after else none,
            children.get(index, [none])[0], start, size))
    directory = b"".join(entries).ljust(-(-len(entries) // 4) * 512, b"\0")
    first = len(sectors)
    sectors += [directory[i:i + 512] for i in range(0, len(directory), 512)]
    table += [*range(first + 1, len(sectors)), 0xFFFFFFFE]
    size = -(-(len(table) + 8) // 128)
    fat = len(sectors)
    table += [0xFFFFFFFD] * size
    packed = struct.pack(f"<{size * 128}I", *table, *[none] * (size * 128 - len(table)))
    header = bytes.fromhex("d0cf11e0a1b11ae1") + bytes(16) + struct.pack(
        "<HHHHH6xIIIIIIIII", 0x3E, 3, 0xFFFE, 9, 6, 0, size, first, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0)
    return header + struct.pack("<109I", *range(fat, fat + size), *[none] * (109 - size)) + b"".join(sectors) + packed


def record(tag, level, body=b""):
    return struct.pack("<II", tag | level << 10 | 0xFFF << 20, len(body)) + body


def paragraph(level, text="", inside=b"", controls=0):
    # 탭(9)과 표가 걸린 자리(11)는 글 안에 제어 글자와 14바이트로 적혀 있다.
    body = text.replace("\t", "\t" + "\0" * 7).encode("utf-16-le") + struct.pack("<H", 11) * controls + bytes(14) * controls + "\r".encode("utf-16-le")
    return record(0x42, level, bytes(24)) + record(0x43, level + 1, body) + inside


def table(level, cells):
    # cells: (행, 열, 칸 안 문단 목록). 문단은 글이거나 이미 만든 레코드(칸 안의 표)
    body = record(0x47, level, b" lbt" + bytes(40)) + record(0x4D, level + 1, bytes(20))
    for row, col, lines in cells:
        body += record(0x48, level + 1, struct.pack("<HIHHHHH", len(lines), 0, 0, col, row, 1, 1) + bytes(18))
        body += b"".join(line if isinstance(line, bytes) else paragraph(level + 1, line) for line in lines)
    return body


def hwp(section, flags=COMPRESSED):
    pack = zlib.compressobj(0, zlib.DEFLATED, -15)
    body = section + record(0x3FF, 0, bytes(5000))
    return ole({(None, "FileHeader"): b"HWP Document File".ljust(32, b"\0") + struct.pack("<II", 0x05010000, flags)
                + bytes(5000), ("BodyText", "Section0"): pack.compress(body) + pack.flush() if flags & COMPRESSED else body})


def read(data):
    return extract_text("[TEST] 식단.hwp", data).splitlines()


def test_calendar_keeps_columns_and_cell_lines():
    inner = paragraph(3, inside=table(4, [(0, 0, ["밥"]), (0, 1, ["국"]), (1, 0, ["김치"])]), controls=1)
    menu = table(1, [(0, 0, ["월"]), (0, 1, ["화"]), (0, 2, ["수"]),
                     (1, 0, ["5", "개천절\n대체공휴일"]), (1, 2, ["7", "수수밥\t①", "", "A|B"]), (2, 1, [inner])])
    data = hwp(paragraph(0, "[TEST] 2026-10 식단표") + paragraph(0, inside=menu, controls=1) + paragraph(0, "[TEST] 표 뒤 안내"))
    assert read(data) == [
        "[TEST] 2026-10 식단표", "", "| 월 | 화 | 수 |", "| --- | --- | --- |",
        "| 5<br>개천절<br>대체공휴일 |  | 7<br>수수밥 ①<br>A\\|B |", "|  | \\| 밥 \\| 국 \\|<br>\\| 김치 \\| \\| |  |", "", "[TEST] 표 뒤 안내"]


def test_footer_hung_on_a_cell_stays_out_of_the_cell():
    foot = record(0x47, 4, b"toof" + bytes(20)) + record(0x48, 5, bytes(34)) + paragraph(5, "[TEST] 꼬리말")
    menu = table(1, [(0, 0, ["월"]), (0, 1, ["화"]), (1, 0, [paragraph(2, "수수밥", controls=0)]),
                     (1, 1, [record(0x42, 3, bytes(24)) + record(0x43, 4, "국".encode("utf-16-le")) + foot])])
    assert read(hwp(paragraph(0, inside=menu, controls=1))) == [
        "| 월 | 화 |", "| --- | --- |", "| 수수밥 | 국 |", "", "[TEST] 꼬리말"]


def test_calendar_in_a_box_keeps_its_empty_days():
    days = table(3, [(0, 1, ["12/1(화)"]), (0, 2, ["12/2(수)"]), (1, 1, ["영어"]), (2, 0, ["12/7(월)"]), (2, 2, ["12/9(수)"]),
                     (3, 2, ["도서 대여", "음악"])])
    box = paragraph(0, inside=table(1, [(0, 0, ["[TEST] 12월 안내", paragraph(2, inside=days, controls=1), "끝"])]), controls=1)
    assert read(hwp(box)) == ["[TEST] 12월 안내", "", "| | 12/1(화) | 12/2(수) |", "| --- | --- | --- |", "| | 영어 | |",
                              "| 12/7(월) | | 12/9(수) |", "| | | 도서 대여 음악 |", "", "끝"]


def test_single_cell_box_is_plain_lines_and_uncompressed_file_works():
    box = paragraph(0, inside=table(1, [(0, 0, ["[TEST] 알림", "우산을 챙겨 주세요"])]), controls=1)
    assert read(hwp(box, flags=0)) == ["[TEST] 알림", "우산을 챙겨 주세요"]


@pytest.mark.parametrize("data, message", [
    (hwp(paragraph(0, "[TEST] 잠긴 글"), COMPRESSED | PASSWORD), LOCKED_MESSAGE),
    (b"[TEST] hwp", BROKEN_MESSAGE),
    (hwp(paragraph(0, "[TEST] 잘린 글"))[:3000], BROKEN_MESSAGE),
    (hwp(paragraph(0, "[TEST] 레코드가 끊긴 글") + struct.pack("<II", 0x43 | 0xFFF << 20, 1 << 30)), BROKEN_MESSAGE),
    (hwp(paragraph(0, "  ")), SAVE_AS_MESSAGE),
    (hwp(paragraph(0, inside=table(1, [(65535, 65535, ["[TEST] 엉뚱한 칸 주소"])]), controls=1)), DOCUMENT_SIZE_MESSAGE),
], ids=["암호", "다른 파일", "잘림", "레코드 끊김", "글 없음", "칸 주소"])
def test_unreadable_files_say_why(data, message):
    with pytest.raises(DocumentFormatError) as error:
        read(data)
    assert str(error.value) == message


def test_unpacked_size_is_limited():
    pack = zlib.compressobj(9, zlib.DEFLATED, -15)
    body = pack.compress(bytes(MAX_DOCUMENT_BYTES * 4)) + pack.flush()
    data = ole({(None, "FileHeader"): b"HWP Document File".ljust(32, b"\0") + struct.pack("<II", 0x05010000, 1) + bytes(5000),
                ("BodyText", "Section0"): body})
    assert len(data) < MAX_DOCUMENT_BYTES
    with pytest.raises(DocumentFormatError, match=DOCUMENT_SIZE_MESSAGE):
        read(data)


def test_distribution_document_cipher_matches_published_example():
    # FIPS-197 부록 C.1의 AES-128 예. 배포용 문서를 푸는 데 쓴다.
    key, packed = bytes(range(16)), bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")
    assert _aes_decrypt(packed * 2, key) == bytes.fromhex("00112233445566778899aabbccddeeff") * 2
