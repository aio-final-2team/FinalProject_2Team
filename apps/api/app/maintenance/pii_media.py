"""중지한 API·worker의 기존 미디어를 변환한다. 경로·원문·키 대신 개수만 출력한다.

python -m app.maintenance.pii_media encrypt|decrypt|rotate
키와 DB 경로 목록이 필요하다. 모르는 파일·종류 충돌·심볼릭 링크는 보존하고 실패로 센다.
"""

import argparse
import os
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


def convert(action, known):
    if not all(os.getenv(name) for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY")):
        raise RuntimeError("변환에는 명시한 개인정보 키 세 개가 필요해요")
    keyring()  # 빈 저장소에서도 키가 없으면 실패한다.
    root = Path(media.settings.media_dir).resolve()
    counts = dict(converted=0, skipped=0, failed=0)
    found = set()
    def inaccessible(_):
        counts["failed"] += 1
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
            if len(fields) != 1:
                raise ValueError("종류가 없거나 충돌해요")
            field, = fields
            target = media.path(name)
            if target == root or not target.is_file():
                raise ValueError("일반 파일이 필요해요")
            data = target.read_bytes()
            encrypted = data.startswith(FILE_MAGIC)
            plain = decrypt_bytes(data, field=field) if encrypted else data
            validate(plain, field)
            if action == "encrypt" and encrypted:
                counts["skipped"] += 1  # 인증과 종류 검사를 통과한 암호문만 재실행에서 건너뛴다.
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
        except Exception:
            counts["failed"] += 1
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("encrypt", "decrypt", "rotate"))
    args = parser.parse_args(argv)
    try:
        if not all(os.getenv(name) for name in ("PII_KEYS", "PII_ACTIVE_KEY", "PII_INDEX_KEY")):
            raise RuntimeError("변환에는 명시한 개인정보 키 세 개가 필요해요")
        keyring()
        with transaction() as connection:
            known = references(connection)
        counts = convert(args.action, known)
    except Exception:
        counts = dict(converted=0, skipped=0, failed=1)
    print(" ".join(f"{key}={value}" for key, value in counts.items()))
    return int(counts["failed"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
