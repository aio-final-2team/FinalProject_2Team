"""[TEST] 메타데이터를 지워도 압축 바이트·픽셀·사진 방향은 유지해요."""

from io import BytesIO
from zlib import crc32

from PIL import Image, PngImagePlugin

import pytest

from app.core.errors import ApiError
from app.core.media import clean, strip_metadata


def encoded(kind, **kwargs):
    output = BytesIO()
    image = Image.new("RGB", (16, 12))
    image.putdata([(x * 13 % 256, x * 37 % 256, x * 71 % 256) for x in range(192)])
    image.save(output, kind, **kwargs)
    return output.getvalue()


def pixels(data):
    with Image.open(BytesIO(data)) as image:
        return image.tobytes()


def jpeg_segment(marker, payload):
    return b"\xff" + bytes([marker]) + (len(payload) + 2).to_bytes(2, "big") + payload


def png_chunk(kind, payload):
    return (len(payload).to_bytes(4, "big") + kind + payload
            + crc32(kind + payload).to_bytes(4, "big"))


def test_jpeg_removes_private_metadata_and_preserves_only_orientation_and_scan():
    exif = Image.Exif()
    exif.update({271: "[TEST] Make", 272: "[TEST] Model", 274: 6,
                 34853: {1: "N", 2: (37., 30., 0.)}})
    original = encoded("JPEG", exif=exif, icc_profile=b"[TEST] ICC")
    extra = b"".join(jpeg_segment(marker, payload) for marker, payload in (
        (0xE1, b"http://ns.adobe.com/xap/1.0/\x00[TEST] location"),
        (0xED, b"Photoshop 3.0\x00[TEST] device"), (0xFE, b"[TEST] comment"),
        (0xEE, b"Adobe\x00[TEST] color")))
    original = original[:2] + extra + original[2:]
    # APP0 유무와 무관하게 방향 EXIF는 SOI 또는 APP0 바로 뒤에 들어가요.
    app0 = original.index(b"\xff\xe0")
    app0_end = app0 + 2 + int.from_bytes(original[app0 + 2:app0 + 4], "big")
    for data in (original, original[:app0] + original[app0_end:]):
        result = strip_metadata(data)
        assert dict(Image.open(BytesIO(result)).getexif()) == {274: 6}
        assert result[result.index(b"\xff\xda"):] == data[data.index(b"\xff\xda"):]
        assert pixels(result) == pixels(data)
        assert b"ICC_PROFILE" in result and b"Adobe\x00[TEST] color" in result
        assert all(value not in result for value in (b"Make", b"Model", b"location", b"device", b"comment"))
        app0 = result.find(b"\xff\xe0")
        insert_at = 2 if app0 < 0 else app0 + 2 + int.from_bytes(result[app0 + 2:app0 + 4], "big")
        assert result[insert_at:insert_at + 2] == b"\xff\xe1"


def test_jpeg_without_metadata_is_identical_and_orientation_one_is_removed():
    original = encoded("JPEG")
    assert strip_metadata(original) == original
    exif = Image.Exif()
    exif.update({271: "[TEST] Make", 274: 1})
    assert strip_metadata(encoded("JPEG", exif=exif)) == original


def test_png_removes_exif_text_and_time_but_preserves_pixels_and_other_chunks():
    exif = Image.Exif()
    exif[271] = "[TEST] Make"
    info = PngImagePlugin.PngInfo()
    info.add_text("device", "[TEST] text")
    info.add_text("location", "[TEST] compressed", zip=True)
    info.add_itxt("gps", "[TEST] unicode")
    original = encoded("PNG", exif=exif, pnginfo=info, icc_profile=b"[TEST] ICC")
    original = original[:-12] + png_chunk(b"tIME", b"\x07\xea\x0c\x02\x01\x02\x03") + original[-12:]
    result = strip_metadata(original)
    assert all(kind not in result for kind in (b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME"))
    assert b"iCCP" in result and not Image.open(BytesIO(result)).getexif()
    assert pixels(result) == pixels(original)
    assert result == encoded("PNG", icc_profile=b"[TEST] ICC")
    assert strip_metadata(result) == result


def test_lossless_webp_removes_exif_xmp_updates_flags_and_preserves_pixels():
    exif = Image.Exif()
    exif[271] = "[TEST] Make"
    original = encoded("WEBP", lossless=True, exif=exif, xmp=b"[TEST] GPS!", icc_profile=b"[TEST] ICC")
    result = strip_metadata(original)
    assert b"EXIF" not in result and b"XMP " not in result
    assert b"ICCP" in result and result[20] == original[20] & ~0x0C
    assert int.from_bytes(result[4:8], "little") == len(result) - 8
    assert not Image.open(BytesIO(result)).getexif()
    assert pixels(result) == pixels(original)
    assert result == encoded("WEBP", lossless=True, icc_profile=b"[TEST] ICC")
    assert strip_metadata(result) == result
    plain = encoded("WEBP", lossless=True)
    assert strip_metadata(plain) == plain


def test_broken_or_unknown_data_is_not_called_clean():
    exif = Image.Exif()
    exif[271] = "[TEST] Make"
    images = [encoded("JPEG", exif=exif), encoded("PNG", exif=exif), encoded("WEBP", exif=exif)]
    cases = [b"", b"unknown", b"\xff\xd8\xff", b"\xff\xd8\xff\xe1\x00\x01", b"RIFF\x00\x00\x00\x00WEBP"]
    for data in images:
        cases.extend(data[:cut] for cut in (2, 10, len(data) // 2, len(data) - 1))
    # 정상 메타데이터 뒤에 잘린 청크/세그먼트가 있어도 부분 정리하지 않아요.
    png = images[1]
    cases.append(png[:-12] + b"\x00\x00\x00\x10tEXtcut")
    cases.append(png[:-1] + bytes([png[-1] ^ 1]))
    for data in cases:
        assert strip_metadata(data) is None


def gps_jpeg(**kwargs):
    exif = Image.Exif()
    exif.update({271: "[TEST] Make", 274: 6, 34853: {1: "N", 2: (37., 30., 0.)}})
    return encoded("JPEG", exif=exif, xmp=b"[TEST] xmp location", **kwargs)


def test_clean_uses_lossless_strip_when_parser_reads_the_file():
    data = gps_jpeg()
    assert clean(data) == strip_metadata(data)


def test_clean_resaves_without_metadata_when_parser_fails_but_image_opens():
    # 영민님 #438 리뷰 재현: 세그먼트 사이에 0x00 한 바이트 → Pillow는 열리지만 조각 파서는 못 읽어요.
    data = gps_jpeg()
    app0 = data.index(b"\xff\xe0")
    cut = app0 + 2 + int.from_bytes(data[app0 + 2:app0 + 4], "big")
    broken = data[:cut] + b"\x00" + data[cut:]
    Image.open(BytesIO(broken)).load()
    assert strip_metadata(broken) is None
    result = clean(broken)
    with Image.open(BytesIO(result)) as image:
        assert not image.getexif() and "xmp" not in image.info
        assert image.size == (12, 16)  # 방향 6을 픽셀에 반영해서 가로·세로가 바뀌어요.
    assert all(value not in result for value in (b"Make", b"location", b"Exif"))


def test_clean_rejects_files_that_neither_parser_nor_pillow_can_read():
    for data in (b"\xff\xd8\xff", gps_jpeg()[:40], b"\x89PNG\r\n\x1a\nbroken"):
        with pytest.raises(ApiError) as error:
            clean(data)
        assert error.value.status == 422
