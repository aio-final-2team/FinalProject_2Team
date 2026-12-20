"""중지한 API·worker의 기존 미디어를 변환한다. 경로·원문·키 대신 개수만 출력한다.

python -m app.maintenance.pii_media encrypt|decrypt|rotate|verify
키와 DB 경로 목록이 필요하다. 기동 encrypt는 비정상 파일을 보존하고 범주별로 알린다.
"""

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import text

from app.core import media
from app.core.db import transaction
from app.core.field_crypto import FILE_MAGIC, decrypt_bytes, encrypt_bytes, keyring
from app.core.pii_fields import MEDIA_FIELDS


def references(connection):
    result = {}
    for item in MEDIA_FIELDS:
        for name in connection.scalars(text(
            f'SELECT "{item.column}" FROM public."{item.table}" WHERE "{item.column}" IS NOT NULL'
        )):
            result.setdefault(name, set()).add(item.field)
    return result


def validate(data, field):
    if field in ("media.class_photo", "media.feed_photo", "media.profile_photo", "media.meal_photo"):
        media.inspect(data)
        # 헤더만 사진인 손상 파일을 변환하지 않는다.
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(data)) as image:
            image.verify()
    elif field == "media.consultation_audio":
        from app.core.consultation_notes import inspect
        inspect(data)
    elif field == "media.growth_video":
        if len(data) < 12 or data[4:8] != b"ftyp":
            raise ValueError("영상 형식을 확인할 수 없어요")
    else:
        raise ValueError("모르는 미디어 종류예요")


def convert(action, known, *, startup=False, errors=None):
    if not all(os.getenv(name) for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY")):
        raise RuntimeError("변환에는 명시한 개인정보 키 세 개가 필요해요")
    keyring()  # 빈 저장소에서도 키가 없으면 실패한다.
    root = Path(media.settings.media_dir).resolve()
    counts = dict(converted=0, skipped=0, failed=0)
    errors = errors if errors is not None else {}
    def failure(category):
        errors[category] = errors.get(category, 0) + 1
        if not startup or category in ("permission_error", "decrypt_error", "missing_key"):
            counts["failed"] += 1
    found = set()
    def inaccessible(error):
        if not isinstance(error, FileNotFoundError):
            failure("permission_error")
    for folder, directories, files in os.walk(root, followlinks=False, onerror=inaccessible):
        for directory in directories[:]:
            target = Path(folder) / directory
            if target.is_symlink():
                found.add(target.relative_to(root).as_posix())
                directories.remove(directory)
        found.update((Path(folder) / name).relative_to(root).as_posix() for name in files)
    for name in sorted(found | set(known)):
        try:
            fields = known.get(name, set())
            if (root / name).is_symlink():
                failure("symlink")
                continue
            if len(fields) != 1:
                failure("unknown_file" if not fields else "conflict")
                continue
            field, = fields
            try:
                target = media.path(name)
            except ValueError:
                failure("symlink" if any(p.is_symlink() for p in (root / name, *(root / name).parents)) else "invalid_format")
                continue
            if target == root or not target.is_file():
                failure("missing_file")
                continue
            with target.open("rb") as handle:
                encrypted = handle.read(len(FILE_MAGIC)) == FILE_MAGIC
                if startup and action == "encrypt" and encrypted:
                    counts["skipped"] += 1
                    continue  # 매 기동에는 헤더만 확인해요. 전체 인증은 verify/rotate가 맡아요.
                handle.seek(0)
                data = handle.read()
            try:
                plain = decrypt_bytes(data, field=field) if encrypted else data
            except KeyError:
                failure("missing_key")
                continue
            except Exception:
                failure("decrypt_error")
                continue
            try:
                validate(plain, field)
            except Exception:
                failure("invalid_format")
                continue
            if action == "encrypt" and encrypted:
                counts["skipped"] += 1
                continue
            if action == "verify":
                if not encrypted:
                    raise ValueError("암호화된 파일이 필요해요")
                counts["skipped"] += 1
                continue
            if action == "decrypt" and not encrypted:
                counts["skipped"] += 1  # 검증한 평문만 되돌리기 재개에서 건너뛰어요.
                continue
            if action != "encrypt" and not encrypted:
                raise ValueError("암호화된 파일이 필요해요")
            output = plain if action == "decrypt" else encrypt_bytes(plain, field=field)
            if action != "decrypt" and decrypt_bytes(output, field=field) != plain:
                raise ValueError("암복호화 왕복이 다르게 나왔어요")
            media.atomic_write(target, output)
            counts["converted"] += 1
        except OSError:
            failure("permission_error")
        except Exception:
            failure("invalid_format")
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("encrypt", "decrypt", "rotate", "verify"))
    args = parser.parse_args(argv)
    errors = {}
    category = "missing_key"
    try:
        if not all(os.getenv(name) for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY")):
            raise RuntimeError("변환에는 명시한 개인정보 키 세 개가 필요해요")
        keyring()
        category = "db_error"
        with transaction() as connection:
            known = references(connection)
        counts = convert(args.action, known, startup=args.action == "encrypt", errors=errors)
    except Exception:
        errors[category] = errors.get(category, 0) + 1
        counts = dict(converted=0, skipped=0, failed=1)
    categories = ("missing_key", "db_error", "decrypt_error", "unknown_file", "missing_file",
                  "invalid_format", "symlink", "conflict", "permission_error")
    print(" ".join(f"{key}={errors.get(key, 0)}" for key in categories), file=sys.stderr)
    print(" ".join(f"{key}={value}" for key, value in counts.items()))
    return int(counts["failed"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
