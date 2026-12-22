"""서비스의 Celery 설정을 그대로 쓰고, 사진·영상 일만 정해진 시간 쉬는 것으로 바꾼 시험용 앱이에요(실제 시간의 1/10)."""
import os
import time

import app.worker as service
from app.core import growth_videos
from app.modules.photos import class_photos

SECONDS = dict(photo=.18, video=.34)


def fake(kind):
    def run(key):
        for what in ("start", "end"):
            with open(os.environ["TRIAL_LOG"], "a") as log:
                log.write(f"{time.time():.4f} {what} {kind} {key}\n")
            if what == "start":
                time.sleep(SECONDS[kind])
    return run


class_photos.run, growth_videos.run = fake("photo"), fake("video")
celery = service.celery_app
routes = celery.conf.task_routes
if os.environ["TRIAL_ORDER"] == "arrival":  # 고치기 전: 온 순서대로
    celery.conf.task_routes = routes | {"yuchion.class_photo": {"queue": "media"}}
elif os.environ["TRIAL_ORDER"] == "turns":  # 비교안: 두 줄에서 번갈아
    celery.conf.task_routes = routes | {"yuchion.class_photo": {"queue": "media"}, "yuchion.growth_video": {"queue": "video"}}
