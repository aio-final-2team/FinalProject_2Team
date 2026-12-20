"""민감 임시는 개발에서 시스템 경로를 허용하고 배포에서는 tmpfs/ramfs를 요구해요."""

import os
from pathlib import Path
from tempfile import TemporaryFile, gettempdir


def directory():
    production = os.getenv("APP_ENV", "development").lower() in ("production", "prod")
    raw = os.environ.get("TMPDIR")
    if not raw and not production:
        raw = gettempdir()
    if not raw or not Path(raw).is_absolute():
        raise RuntimeError("TMPDIR에 민감 임시 저장소의 절대 경로가 필요해요")
    path = Path(raw).resolve(strict=True)
    with TemporaryFile(dir=path):
        pass  # 존재·쓰기·생성 실패를 폴백 없이 전파해요.
    if production:
        # Linux 컨테이너 mountinfo에서 가장 깊은 마운트를 확인해요.
        mounts = []
        for position, line in enumerate(Path("/proc/self/mountinfo").read_text().splitlines()):
            left, right = line.split(" - ", 1)
            mount = Path(left.split()[4].replace("\\040", " ").replace("\\134", "\\"))
            if path.is_relative_to(mount):
                mounts.append((len(mount.parts), position, right.split()[0]))
        if not mounts or max(mounts)[2] not in ("tmpfs", "ramfs"):
            raise RuntimeError("배포 TMPDIR은 메모리 파일시스템이어야 해요")
    return path
