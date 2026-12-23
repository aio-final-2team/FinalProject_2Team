"""MEDIA_DIR에서 살아 있는 사진 행이 없는 파일(고아)을 찾는다. --apply일 때만 지운다.

피드 사진(바로 아래), 아이 프로필 사진(profiles/, 0021), 성장 영상(videos/, 0026)을 본다.
"""

import argparse
import logging
import os
import time
from pathlib import Path

from sqlalchemy import text

from app.core import media
from app.core.db import transaction


def root():
    return Path(media.settings.media_dir).resolve()


def safe_path(name):
    """DB나 목록에서 온 이름이 MEDIA_DIR 밖을 가리키면 거부한다."""
    base = root()
    target = (base / name).resolve()
    if target == base or not target.is_relative_to(base):
        raise ValueError(f"MEDIA_DIR 밖 경로예요: {name}")
    return target


def live_paths(connection):
    live = set(connection.scalars(text("""
        SELECT p.storage_path FROM feed_photos p JOIN feed_posts f ON (f.id,f.org_id)=(p.post_id,p.org_id)
        WHERE f.deleted_at IS NULL
    """)))
    if connection.scalar(text("SELECT to_regclass('class_photos') IS NOT NULL")):
        live.update(connection.scalars(text("SELECT storage_path FROM class_photos WHERE status<>'removed'")))
    return live


def live_profiles(connection):
    return set(connection.scalars(text("SELECT profile_photo_path FROM children WHERE profile_photo_path IS NOT NULL")))


def live_videos(connection):
    return set(connection.scalars(text("SELECT storage_path FROM growth_videos WHERE storage_path IS NOT NULL")))


def orphans(connection, min_age=600):
    """피드 사진은 MEDIA_DIR 바로 아래(media.save), 아이 프로필 사진은 profiles/, 성장 영상은 videos/에 저장된다.
    그 밖의 하위 폴더(모의 모드의 mock/, 원별 급식 참고 사진 meals/, 상담 녹음 consultations/)는 보지 않는다.
    링크와 막 올라오는 파일(min_age초 안)도 뺀다. 만들고 있는 영상은 인코딩 제한(180초)이 min_age보다 짧아 걸리지 않는다."""
    base, live, found = root(), live_paths(connection), []
    newest = time.time() - min_age
    for entry in os.scandir(base):
        if not entry.is_file(follow_symlinks=False) or entry.name in live:
            continue
        if entry.stat(follow_symlinks=False).st_mtime > newest:
            continue
        found.append(entry.name)
    # 퇴소로 경로를 비웠는데 파일 삭제가 실패했거나, 복원 뒤 다시 적용으로 경로가 비워진 프로필 파일
    # 탈퇴·만료로 영상 행을 지웠거나 경로를 비웠는데 파일 삭제가 실패한 성장 영상
    for folder, live_sub in (("profiles", live_profiles(connection)), ("videos", live_videos(connection))):
        if not (base / folder).is_dir():
            continue
        for entry in os.scandir(base / folder):
            name = f"{folder}/{entry.name}"
            if entry.is_file(follow_symlinks=False) and name not in live_sub \
                    and entry.stat(follow_symlinks=False).st_mtime <= newest:
                found.append(name)
    return sorted(found)


def sweep(apply=False, min_age=600):
    with transaction() as connection:
        found = orphans(connection, min_age)
    if apply:
        for name in found:
            safe_path(name).unlink(missing_ok=True)
    return found


def sweep_daily():
    """매일 도는 정리. 생긴 지 하루가 안 된 파일은 남긴다. 손으로 돌리는 명령과 복원은 이 확인 없이 sweep을 쓴다.
    지울 파일이 남길 파일보다 많으면 빈 DB나 옛 DB에 붙었을 수 있어 지우지 않는다."""
    found = sweep(min_age=86400)
    with transaction() as connection:
        live = live_paths(connection) | live_profiles(connection) | live_videos(connection)
    kept = sum((root() / name).is_file() for name in live)
    if len(found) > kept:
        logging.getLogger(__name__).error("남은 파일 정리 멈춤: 지울 파일이 남길 파일보다 많아요. delete=%s keep=%s", len(found), kept)
        return None
    return sweep(apply=True, min_age=86400)


def main(argv=None):
    parser = argparse.ArgumentParser(description="고아 사진 파일 점검. 기본은 목록만 출력해요.")
    parser.add_argument("--apply", action="store_true", help="찾은 고아 파일을 실제로 지워요")
    parser.add_argument("--min-age", type=int, default=600, help="이 초보다 최근에 생긴 파일은 건너뛰어요")
    args = parser.parse_args(argv)
    found = sweep(args.apply, args.min_age)
    for name in found:
        print(name)
    print(f"고아 파일 {len(found)}개" + (" 지움" if args.apply else " (지우려면 --apply)"))


if __name__ == "__main__":
    main()
