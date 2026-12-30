"""보호자가 지금 볼 수 있는 앨범 사진으로만 성장 영상을 만들어요."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
import logging
import subprocess
from uuid import UUID, uuid4

import imageio_ffmpeg

from app import backend
from app.core import media
from app.core.errors import ApiError

PHOTO_SECONDS, TRANSITION_SECONDS, MIN_PHOTOS, MAX_PHOTOS = 2.5, 0.5, 3, 12
# ffmpeg 기본(자동)은 컨테이너 cpus 한도를 몰라 서버 코어를 전부 잡아요. 쓸 스레드 수를 서버에 맞춰 정해요.
THREADS = str(max(1, int(os.getenv("GROWTH_VIDEO_THREADS", "1"))))
EXPIRED = "사진이 지워졌거나 볼 수 없게 됐어요. 영상을 다시 만들어 주세요."
FAILED = "영상을 만들지 못했어요. 다시 만들어 주세요."
# 만들다가 일꾼이 꺼지면 상태가 그대로 남아요. 줄에서 기다리는 시간에 인코딩 상한(180초)을 더해도 넉넉한 때부터 다시 만들게 해요.
STUCK_AFTER = timedelta(minutes=15)
log = logging.getLogger(__name__)


def guardian(user, child):
    if child is None or child["org_id"] != user.org_id:
        raise ApiError(404, "NOT_FOUND")
    backend.feed.guardian_check(user, child["id"])


@contextmanager
def locked(video_id):
    child = backend.growth_videos.child_id(video_id)
    with backend.growth_videos.session(child) as videos:
        yield videos, videos.get(video_id)


def source_items(row, viewer=None):
    author = backend.users.get_user(row["requester_id"])
    if author is None or not author.is_active or author.org_id != row["org_id"]:
        raise ApiError(404, "NOT_FOUND")
    backend.feed.guardian_check(author, row["child_id"])
    items = []
    for photo_id in row["photo_ids"]:
        photo = backend.feed.file(author, photo_id)
        if viewer is not None and viewer.id != author.id:
            backend.feed.file(viewer, photo_id)
        if row["child_id"] not in photo["child_ids"] or not media.path(photo["storage_path"]).is_file():
            raise ApiError(404, "NOT_FOUND")
        items.append(photo)
    return items


def sources(row, viewer=None):
    return [media.path(photo["storage_path"]) for photo in source_items(row, viewer)]


def photo_view(photo):
    return {
        "file_url": f"/api/v1/photos/{photo['id']}/file",
        "created_at": photo["created_at"],
        "lane": photo.get("lane", "class"),
    }


def view(row, items=()):
    return row | {
        "file_url": f"/api/v1/growth-videos/{row['id']}/file" if row["status"] == "done" else None,
        "photos": [photo_view(photo) for photo in items],
    }


def refresh(videos, row, viewer=None):
    if row["status"] in ("expired", "failed"):
        return []
    # 보호자가 볼 때만 바꿔요. 일꾼이 아직 만드는 중이었다면 끝낸 파일을 버리고, 보호자는 새로 만들 수 있어요.
    if viewer is not None and row["status"] != "done" and datetime.now(timezone.utc) - row["created_at"] > STUCK_AFTER:
        row.update(status="failed", error=FAILED)
        videos.save(row)
        return []
    try:
        items = source_items(row, viewer)
        if row["status"] == "done" and not media.path(row["storage_path"]).is_file():
            raise ApiError(404, "NOT_FOUND")
        return items
    except ApiError:
        if row["storage_path"]:
            media.remove(row["storage_path"])
        row.update(status="expired", storage_path=None, size_bytes=None, error=EXPIRED)
        videos.save(row)
        return []


def create(user, child_id):
    with backend.growth_videos.session(child_id) as videos:
        guardian(user, videos.child)
        active = videos.active()
        if active:
            items = refresh(videos, active, user)
            if active["status"] in ("queued", "running"):
                return view(active, items), False
        photos = {}
        for lane, target in (("org", user.org_id), ("class", videos.child["classroom_id"])):
            album = backend.feed.album(user, lane, target, child_id, 1, MAX_PHOTOS, "-created_at")
            photos.update((p["id"], p) for p in album["items"])
        recent = sorted(photos.values(), key=lambda p: (p["created_at"], p["id"]), reverse=True)[:MAX_PHOTOS]
        if len(recent) < MIN_PHOTOS:
            raise ApiError(422, "VALIDATION_FAILED", problem="아이 앨범에 보이는 사진이 3장 이상 필요해요.")
        row = {"id": uuid4(), "org_id": user.org_id, "child_id": child_id, "requester_id": user.id,
               "status": "queued", "photo_ids": [p["id"] for p in reversed(recent)], "storage_path": None,
               "size_bytes": None, "created_at": datetime.now(timezone.utc), "error": None}
        items = source_items(row)
        videos.save(row)
        return view(row, items), True


def detail(user, video_id):
    with locked(video_id) as (videos, row):
        if row is None or row["org_id"] != user.org_id:
            raise ApiError(404, "NOT_FOUND")
        guardian(user, videos.child)
        items = refresh(videos, row, user)
        return view(row, items)


def latest(user, child_id):
    with backend.growth_videos.session(child_id) as videos:
        guardian(user, videos.child)
        row = videos.latest()
        if row is None:
            return []
        items = refresh(videos, row, user)
        return [view(row, items)]


def queue_failed(video_id):
    video_id = UUID(str(video_id))
    with locked(video_id) as (videos, row):
        if row and row["status"] in ("queued", "running"):
            row.update(status="failed", error=FAILED)
            videos.save(row)


def encode(paths, output):
    seconds = 1.0 if os.getenv("GROWTH_VIDEO_TEST_SECONDS") == "1" else PHOTO_SECONDS
    args = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-y", "-v", "error", "-filter_complex_threads", THREADS]
    filters = []
    for index, path in enumerate(paths):
        args += ["-loop", "1", "-t", str(seconds), "-i", str(path)]
        filters.append(f"[{index}:v]scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,"
                       f"setsar=1,fps=25,format=yuv420p,settb=AVTB,setpts=PTS-STARTPTS[v{index}]")
    last = "v0"
    for index in range(1, len(paths)):
        filters.append(f"[{last}][v{index}]xfade=transition=fade:duration={TRANSITION_SECONDS}:"
                       f"offset={(seconds-TRANSITION_SECONDS)*index}[x{index}]")
        last = f"x{index}"
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([*args, "-filter_complex", ";".join(filters), "-map", f"[{last}]", "-an", "-c:v", "libx264",
                    "-threads", THREADS, "-preset", "fast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    "-t", str(len(paths)*seconds-(len(paths)-1)*TRANSITION_SECONDS), str(output)],
                   capture_output=True, check=True, timeout=180)


def run(video_id):
    video_id, output, kept = UUID(str(video_id)), None, False
    try:
        with locked(video_id) as (videos, row):
            if row is None or row["status"] != "queued":
                return
            refresh(videos, row)
            if row["status"] != "queued":
                return
            paths = sources(row)
            row["status"] = "running"
            videos.save(row)
        name = ("mock/" if backend.growth_videos.__name__.startswith("app.mock.") else "") + f"videos/{uuid4()}.mp4"
        output = media.path(name)
        encode(paths, output)
        finished = False
        with locked(video_id) as (videos, row):
            if row and row["status"] == "running":
                refresh(videos, row)
                if row["status"] == "running":
                    row.update(status="done", storage_path=name, size_bytes=output.stat().st_size)
                    videos.save(row)
                    finished = True
        kept = finished
    except Exception as error:
        log.error("영상 만들기 실패 id=%s error_type=%s", video_id, type(error).__name__)
        queue_failed(video_id)
    finally:
        if output is not None and not kept:
            output.unlink(missing_ok=True)
