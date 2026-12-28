"""한글 5.0 파일(.hwp)에서 글을 꺼낸다. 내는 모양은 document_text가 .hwpx에서 내는 것과 같다.

.hwp는 OLE 묶음이다. 본문은 BodyText/Section0… 안에 '레코드'가 차례로 이어져 있고, 레코드마다 깊이(level)가 있어
문단 → 표 → 칸 → 칸 안 문단으로 내려간다. 배포용 문서는 같은 내용이 ViewText에 잠겨 있고 푸는 열쇠도 파일 안에 있다.
"""

from io import BytesIO
import re
import struct
import zlib

import olefile

from app.core.constants import DOCUMENT_SIZE_MESSAGE, MAX_DOCUMENT_BYTES
from app.core.document_text import SAVE_AS_MESSAGE, _place_cells
from app.modules.documents.parsing import DocumentFormatError

LOCKED_MESSAGE = "암호가 걸린 한글 파일이라 읽지 못했어요. 암호를 풀어 다시 올려 주세요"
BROKEN_MESSAGE = "한글 파일이 깨져서 읽지 못했어요. 한글에서 다시 저장해 올려 주세요"

# FileHeader 속성 비트
_COMPRESSED, _PASSWORD, _DISTRIBUTION, _DRM = 1 << 0, 1 << 1, 1 << 2, 1 << 4
# 레코드 종류
_LOCK_DATA, _PARA, _PARA_TEXT, _CONTROL, _LIST, _TABLE = 0x1C, 0x42, 0x43, 0x47, 0x48, 0x4D
_MAX_RECORDS = 500_000
_MAX_DEPTH = 30  # 표 안의 표 깊이. 실제 문서는 두세 겹이다.


def hwp_to_markdown(data: bytes) -> str:
    """암호·깨짐·너무 큼은 서로 다른 DocumentFormatError로 알린다. 글이 없으면 빈 글을 돌려준다."""
    if data.startswith(b"HWP Document File V"):
        raise DocumentFormatError("한글 97이나 그 전 형식이라 읽지 못했어요. " + SAVE_AS_MESSAGE)
    try:
        lines = []
        for section in _sections(data):
            records = _records(section)
            lines.extend(_lines(records, 0, len(records), None, 0))
        return "\n".join(lines).strip("\n")
    except DocumentFormatError:
        raise
    except (OSError, ValueError, IndexError, struct.error, zlib.error) as error:
        raise DocumentFormatError(BROKEN_MESSAGE) from error


def _sections(data) -> list[bytes]:
    """본문 조각들을 잠금과 압축을 풀어 차례대로."""
    with olefile.OleFileIO(BytesIO(data)) as ole:
        header = ole.openstream("FileHeader").read()
        if not header.startswith(b"HWP Document File"):
            raise ValueError("FileHeader")
        flags = struct.unpack_from("<I", header, 36)[0]
        if flags & (_PASSWORD | _DRM):
            raise DocumentFormatError(LOCKED_MESSAGE)
        storage = "ViewText" if flags & _DISTRIBUTION else "BodyText"
        found = [path for path in ole.listdir()
                 if len(path) == 2 and path[0] == storage and re.fullmatch(r"Section\d+", path[1])]
        if not found:
            raise ValueError(storage)
        found.sort(key=lambda path: int(path[1][len("Section"):]))
        left, out = MAX_DOCUMENT_BYTES, []
        for path in found:
            raw = ole.openstream(path).read()
            if flags & _DISTRIBUTION:
                raw = _unlock(raw)
            if flags & _COMPRESSED:
                unpacker = zlib.decompressobj(-15)
                raw = unpacker.decompress(raw, left + 1)
                if len(raw) <= left and not unpacker.eof:
                    raise ValueError("압축이 중간에 끊겼다")
            left -= len(raw)
            if left < 0:
                raise DocumentFormatError(DOCUMENT_SIZE_MESSAGE)
            out.append(raw)
        return out


def _records(data) -> list[tuple[int, int, bytes]]:
    """(종류, 깊이, 내용) 목록. 머리 4바이트에 종류 10비트·깊이 10비트·크기 12비트가 있다."""
    records, at = [], 0
    while at + 4 <= len(data):
        head = struct.unpack_from("<I", data, at)[0]
        size, at = head >> 20, at + 4
        if size == 0xFFF:  # 큰 레코드는 크기를 뒤에 따로 적는다.
            size, at = struct.unpack_from("<I", data, at)[0], at + 4
        if at + size > len(data):
            raise ValueError("레코드가 중간에 끊겼다")
        records.append((head & 0x3FF, head >> 10 & 0x3FF, data[at:at + size]))
        at += size
        if len(records) > _MAX_RECORDS:
            raise DocumentFormatError(DOCUMENT_SIZE_MESSAGE)
    return records


def _inside(records, start, end) -> int:
    """start 레코드에 딸린(더 깊은) 레코드가 끝나는 자리."""
    level, at = records[start][1], start + 1
    while at < end and records[at][1] > level:
        at += 1
    return at


def _lines(records, start, end, aside, depth) -> list[str]:
    """문단마다 글 한 줄. 문단에 걸린 표와 글 상자·머리말·각주의 문단은 그 줄 뒤에 둔다.
    aside는 표 안에서만 있는 목록이다. 칸에 걸린 머리말·꼬리말은 칸 글이 아니라서 여기 모아 표 뒤에 둔다."""
    if depth > _MAX_DEPTH:
        raise ValueError("너무 깊다")
    lines, at = [], start
    while at < end:
        if records[at][0] != _PARA:
            at += 1
            continue
        stop, level = _inside(records, at, end), records[at][1]
        text, controls = [], []
        at += 1
        while at < stop:
            kind, deep, body = records[at]
            if kind == _CONTROL and deep == level + 1:
                last = _inside(records, at, stop)
                controls.append((body[3::-1], body, at, last))  # 이름은 거꾸로 적혀 있다(" lbt" → "tbl ").
                at = last
                continue
            if kind == _PARA_TEXT and deep == level + 1:
                text.append(body)
            at += 1
        written, after = _text(b"".join(text), controls), []
        for name, _, first, last in controls:
            if name == b"tbl ":
                after.extend(_table_lines(records, first, last, aside, depth + 1))
            elif name in (b"head", b"foot") and aside is not None:
                aside.extend(_lines(records, first + 1, last, None, depth + 1))
            elif name != b"tcmt":  # 숨은 설명은 인쇄되지 않는 글이다.
                after.extend(_lines(records, first + 1, last, aside, depth + 1))
        if written or not after:  # 표만 걸린 빈 문단은 줄을 따로 두지 않는다.
            lines.append(written)
        lines.extend(after)
    return lines


def _text(data, controls) -> str:
    """UTF-16 글자들. 32보다 작은 값은 제어 글자이고 1~23은 대부분 뒤에 14바이트가 더 붙는다."""
    units = struct.unpack(f"<{len(data) // 2}H", data[:len(data) // 2 * 2])
    out, at, control = [], 0, 0
    while at < len(units):
        unit = units[at]
        at += 1
        if unit >= 32:
            # 한글 전용 기호는 0xF0000대인데 두 바이트에 담으려고 0xA000대로 옮겨 적는다.
            out.append(chr(unit + 0xE6000) if 0xA000 <= unit <= 0xA48C else chr(unit))
        elif unit in (0, 10):
            out.append("\n")
        elif unit in (30, 31):  # 묶음 빈칸·고정폭 빈칸
            out.append(" ")
        elif unit not in (13, 24, 25, 26, 27, 28, 29):
            if unit == 9:
                out.append("\t")
            elif unit not in (4, 5, 6, 7, 8, 19, 20):  # 레코드가 따로 있는 개체. 나온 차례가 같다.
                if control < len(controls) and controls[control][0] == b"tcps":
                    out.append(_overlapped(controls[control][1]))
                control += 1
            at += 7
    return "".join(out).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _overlapped(body) -> str:
    """글자 겹치기(원 안의 숫자 등)에 든 글자."""
    count = struct.unpack_from("<H", body, 4)[0] if len(body) >= 6 else 0
    return body[6:6 + count * 2].decode("utf-16-le", "replace")


def _table_lines(records, start, end, aside, depth) -> list[str]:
    level = records[start][1] + 1
    table = next((at for at in range(start + 1, end) if records[at][0] == _TABLE and records[at][1] == level), None)
    if table is None:
        return []
    lines = _lines(records, start + 1, table, aside, depth)  # 표 레코드 앞의 문단은 표 제목(캡션)이다.
    cells, at, below = [], table + 1, [] if aside is None else aside
    while at < end:
        kind, deep, body = records[at]
        stop = at + 1
        if kind == _LIST:
            while stop < end and (records[stop][1] > deep or (records[stop][1] == deep and records[stop][0] != _LIST)):
                stop += 1
            col, row = struct.unpack_from("<HH", body, 8) if len(body) >= 12 else (0, len(cells))
            cells.append(((row, col), _lines(records, at + 1, stop, below, depth)))
        at = stop
    return lines + _place_cells(cells, aside is not None) + (below if aside is None else [])


# 배포용 문서: 첫 레코드 256바이트에 본문을 잠근 AES-128 열쇠가 섞여 있다.

def _unlock(data) -> bytes:
    head = struct.unpack_from("<I", data)[0]
    if head & 0x3FF != _LOCK_DATA or head >> 20 != 256 or len(data) < 260:
        raise ValueError("배포용 머리")
    seed = struct.unpack_from("<I", data, 4)[0]
    offset = 4 + (seed & 0xF)
    mixed, at = bytearray(data[4:260]), 0

    def rand():
        nonlocal seed
        seed = (seed * 214013 + 2531011) & 0xFFFFFFFF
        return seed >> 16 & 0x7FFF

    while at < 256:
        key, count = rand() & 0xFF, (rand() & 0xF) + 1
        for spot in range(max(at, 4), min(at + count, 256)):
            mixed[spot] ^= key
        at += count
    return _aes_decrypt(data[260:], bytes(mixed[offset:offset + 16]))


def _times(a, b) -> int:
    product = 0
    while b:
        product ^= a if b & 1 else 0
        a = (a << 1) ^ (0x11B if a & 0x80 else 0)
        b >>= 1
    return product


def _aes_decrypt(data, key) -> bytes:
    """AES-128 ECB. 블록마다 같은 일을 하므로 바이트 자리 16개씩 묶어 한꺼번에 바꾼다."""
    sbox = [0x63] * 256
    p = q = 1
    while True:  # 3의 거듭제곱(p)과 그 역수(q)를 같이 돌려 치환표를 만든다.
        p, q = _times(p, 3), _times(q, 0xF6)
        sbox[p] = 0x63 ^ q ^ (q << 1 | q >> 7) & 0xFF ^ (q << 2 | q >> 6) & 0xFF ^ (q << 3 | q >> 5) & 0xFF \
            ^ (q << 4 | q >> 4) & 0xFF
        if p == 1:
            break
    words, power = [key[i:i + 4] for i in range(0, 16, 4)], 1
    for i in range(4, 44):
        word = words[-1]
        if i % 4 == 0:
            word = bytes([sbox[word[1]] ^ power, sbox[word[2]], sbox[word[3]], sbox[word[0]]])
            power = _times(power, 2)
        words.append(bytes(a ^ b for a, b in zip(words[-4], word)))
    keys = b"".join(words)
    undo = bytes(sbox.index(value) for value in range(256))
    scale = {n: bytes(_times(value, n) for value in range(256)) for n in (14, 11, 13, 9)}
    size = len(data) // 16

    def mix(planes):
        total = 0
        for plane in planes:
            total ^= int.from_bytes(plane, "big")
        return total.to_bytes(size, "big")

    state = [data[i:size * 16:16].translate(bytes(value ^ keys[160 + i] for value in range(256))) for i in range(16)]
    for turn in range(9, -1, -1):
        state = [state[(i - 4 * (i % 4)) % 16].translate(bytes(value ^ keys[turn * 16 + i] for value in undo))
                 for i in range(16)]
        if turn:
            state = [mix(state[i - i % 4 + (i + step) % 4].translate(scale[n])
                         for step, n in enumerate((14, 11, 13, 9))) for i in range(16)]
    out = bytearray(size * 16)
    for i in range(16):
        out[i::16] = state[i]
    return bytes(out)
