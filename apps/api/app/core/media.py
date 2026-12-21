"""가상 사진 파일. 공개 정적 경로 없이 UUID 이름으로만 저장해요."""

from hashlib import sha256
from io import BytesIO
import logging
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from uuid import uuid4
from zlib import crc32

from PIL import Image, ImageOps

from app.core.config import settings
from app.core.constants import MAX_PHOTO_BYTES
from app.core.errors import ApiError
from app.core.field_crypto import decrypt_bytes, encrypt_bytes


def strip_metadata(data: bytes) -> bytes | None:
    """압축된 픽셀은 그대로 두고 메타데이터만 지워요. 구조를 끝까지 읽지 못하면 None이에요."""
    try:
        if data.startswith(b"\xff\xd8"):
            parts, pos, insert_at, orientation = [data[:2]], 2, 1, 1
            while pos < len(data):
                start = pos
                if data[pos] != 0xFF:
                    return None
                while data[pos] == 0xFF:
                    pos += 1
                marker = data[pos]
                pos += 1
                if marker in (0x00, 0xD8, 0xD9):
                    return None
                if marker == 0x01 or 0xD0 <= marker <= 0xD7:
                    parts.append(data[start:pos])
                    continue
                size = int.from_bytes(data[pos:pos + 2], "big")
                end = pos + size
                if size < 2 or end > len(data):
                    return None
                if marker == 0xDA:
                    if b"\xff\xd9" not in data[end:]:
                        return None
                    if orientation != 1:
                        exif = Image.Exif()
                        exif[274] = orientation
                        payload = exif.tobytes()
                        parts.insert(insert_at, b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload)
                    return b"".join(parts) + data[start:]
                payload = data[pos + 2:end]
                if marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
                    exif = Image.Exif()
                    exif.load(payload)
                    orientation = exif.get(274, orientation)
                if marker not in (0xE1, 0xED, 0xFE):
                    parts.append(data[start:end])
                    if marker == 0xE0:
                        insert_at = len(parts)
                pos = end
        elif data.startswith(b"\x89PNG\r\n\x1a\n"):
            parts, pos = [data[:8]], 8
            if data[8:16] != b"\x00\x00\x00\rIHDR":
                return None
            while pos < len(data):
                size = int.from_bytes(data[pos:pos + 4], "big")
                kind, end = data[pos + 4:pos + 8], pos + size + 12
                if end > len(data) or crc32(data[pos + 4:end - 4]) != int.from_bytes(data[end - 4:end], "big"):
                    return None
                if kind not in (b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME"):
                    parts.append(data[pos:end])
                pos = end
                if kind == b"IEND":
                    return b"".join(parts) if size == 0 and pos == len(data) else None
        elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            if int.from_bytes(data[4:8], "little") + 8 != len(data):
                return None
            parts, pos = [data[:12]], 12
            while pos < len(data):
                kind = data[pos:pos + 4]
                size = int.from_bytes(data[pos + 4:pos + 8], "little")
                end = pos + 8 + size + size % 2
                if pos + 8 > len(data) or end > len(data):
                    return None
                chunk = data[pos:end]
                if kind == b"VP8X":
                    if size != 10:
                        return None
                    chunk = chunk[:8] + bytes([chunk[8] & ~0x0C]) + chunk[9:]
                if kind not in (b"EXIF", b"XMP "):
                    parts.append(chunk)
                pos = end
            result = b"".join(parts)
            return result[:4] + (len(result) - 8).to_bytes(4, "little") + result[8:]
    except Exception:
        return None
    return None


def clean(data: bytes) -> bytes:
    """저장할 사진 바이트. 위치·기기 정보가 원본째 남지 않게, 조각을 못 읽으면 다시 저장하고 그것도 안 되면 거절해요."""
    stripped = strip_metadata(data)
    if stripped is not None:
        return stripped
    try:
        with Image.open(BytesIO(data)) as image:
            image.load()
            kind, icc = image.format, image.info.get("icc_profile")
            # 방향은 픽셀에 반영하고, 원본 info(EXIF·XMP·글 조각)는 비워서 새 파일에 안 따라가게 해요.
            fresh = ImageOps.exif_transpose(image)
            fresh.info.clear()
            output = BytesIO()
            fresh.save(output, kind, icc_profile=icc, **({"quality": 95} if kind in ("JPEG", "WEBP") else {}))
            return output.getvalue()
    except Exception:
        raise ApiError(422, "VALIDATION_FAILED", field="files", problem="사진 파일을 읽을 수 없어요.") from None


def inspect(data):
    if not data or len(data) > MAX_PHOTO_BYTES:
        raise ApiError(422, "VALIDATION_FAILED", field="files", problem="사진은 5MB 이하여야 해요.")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        kind, extension = "image/png", "png"
    elif data.startswith(b"\xff\xd8\xff"):
        kind, extension = "image/jpeg", "jpg"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        kind, extension = "image/webp", "webp"
    else:
        raise ApiError(422, "VALIDATION_FAILED", field="files", problem="jpeg·png·webp만 올려 주세요.")
    return {"media_type": kind, "extension": extension, "size_bytes": len(data), "sha256": sha256(data).hexdigest()}


def save(data, metadata, *, field, file_id=None, mock=False):
    name = ("mock/" if mock else "") + f"{file_id or uuid4()}.{metadata['extension']}"
    write(name, data, field=field)
    return name


def write(name, data, *, field):
    sealed = encrypt_bytes(data, field=field)
    target = path(name)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, sealed)


def atomic_write(target, data):
    """같은 파일시스템에서 교체해 중단돼도 기존 파일을 보존해요."""
    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, prefix=".pii-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read(name, *, field):
    return decrypt_bytes(path(name).read_bytes(), field=field)


def path(name):
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("미디어 저장소 안의 상대 경로가 필요해요")
    root = Path(settings.media_dir).resolve()
    target = root / relative
    if any(item.is_symlink() for item in (target, *target.parents) if item != root and root in item.parents):
        raise ValueError("미디어 심볼릭 링크는 사용할 수 없어요")
    return target


def remove(name):
    path(name).unlink(missing_ok=True)


def remove_files(names):
    """커밋 뒤 파일을 정리해요. 디스크 오류는 고아 파일 정리에 맡겨요."""
    for name in names:
        if name:
            try:
                remove(name)
            except OSError:
                logging.getLogger(__name__).warning("media_delete_failed path=%s", name)


def reset_mock():
    """메모리를 초기화할 때 mock 파일만 지워요. DB 파일은 건드리지 않아요."""
    root = path("mock")
    if root.exists():
        shutil.rmtree(root)
