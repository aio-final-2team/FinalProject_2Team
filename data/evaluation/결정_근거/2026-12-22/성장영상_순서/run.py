"""[TEST] 사진이 밀려 있을 때 성장 영상을 꺼내는 세 방식을 실제 Redis와 일꾼으로 비교해요. 저장소 맨 위에서 python "<이 파일>" (약 1분).

arrival=온 순서대로(고치기 전), first=영상 먼저(고른 것), turns=두 줄에서 번갈아. redis-server가 깔려 있어야 해요. DB는 쓰지 않아요.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "compose.yaml").exists())
PORT = os.getenv("TRIAL_PORT", "16399")  # 장면마다 Redis를 따로 띄워요
WORK = Path(tempfile.mkdtemp())


def env(order, log):
    return os.environ | dict(PYTHONPATH=os.pathsep.join(map(str, (HERE, ROOT / "apps/api", ROOT))), TRIAL_ORDER=order, TRIAL_LOG=str(log),
                             CELERY_BROKER_URL=f"redis://127.0.0.1:{PORT}/0", DATA_BACKEND="db", RUN_IN="worker", JWT_SECRET="x" * 40,
                             DATABASE_URL="postgresql+psycopg://x:x@127.0.0.1:1/x", PHOTO_AI_BACKEND="off", LANGSMITH_TRACING="")


def worker(order, log):
    queues = "media,video" if order == "turns" else "media"
    return subprocess.Popen([sys.executable, "-m", "celery", "-A", "trial_app:celery", "worker", "-Q", queues, "--pool=threads", "--concurrency=4",
                             "--loglevel=WARNING", "--without-gossip", "--without-mingle"], env=env(order, log), cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop(process):
    process.send_signal(signal.SIGTERM)
    process.wait(30)


def send(order, log, photos, videos):
    code = (f"from trial_app import service as s;[s.class_photo.apply_async(args=[f'p{{i}}']) for i in range({photos})];"
            f"[s.growth_video.apply_async(args=[f'v{{i}}']) for i in range({videos})]")
    subprocess.run([sys.executable, "-c", code], env=env(order, log), cwd=ROOT, check=True)
    return time.time()


def rows(log):
    lines = [line.split() for line in log.read_text().splitlines()] if log.exists() else []
    return sorted((float(at), what, kind, key) for at, what, kind, key in lines)


def finished(log):
    return len({key for _, what, _, key in rows(log) if what == "end"})


def wait(log, count, limit=40):
    end = time.time() + limit
    while finished(log) < count and time.time() < end:
        time.sleep(.1)
    return finished(log)


def redis(*args):
    return subprocess.run(["redis-cli", "-p", PORT, *args], check=True, capture_output=True, text=True).stdout


def fresh(name):
    redis("flushall")
    return WORK / f"{name}.log"


def crowd(order, videos):
    """일꾼이 떠 있을 때 사진 120장 뒤에 영상을 넣는다."""
    log = fresh(f"{order}-{videos}")
    process = worker(order, log)
    wait_ready()
    sent = send(order, log, 120, videos)
    done = wait(log, 120 + videos)
    stop(process)
    data, running, full, last, most = rows(log), set(), 0.0, None, 0
    for at, what, kind, key in data:
        if last and sum(k[0] == "v" for k in running) == 4:
            full += at - last
        (running.add if what == "start" else running.discard)(key)
        most, last = max(most, sum(k[0] == "v" for k in running)), at
    photos = [at for at, what, kind, _ in data if what == "start" and kind == "photo"]
    first = next(at for at, what, kind, _ in data if what == "start" and kind == "video")
    return dict(done=done, photos_before_first_video=sum(at < first for at in photos), first_video_wait_s=round(max(0, first - sent), 2),
                photo_longest_gap_s=round(max(b - a for a, b in zip(photos, photos[1:])), 2), all_slots_video_s=round(full, 2), videos_at_once=most)


def wait_ready():
    # 일꾼이 붙으면 Redis에 연결이 생긴다.
    for _ in range(300):
        if "cmd=brpop" in redis("client", "list"):
            return
        time.sleep(.1)
    raise SystemExit("일꾼이 뜨지 않음")


def handover(sender, receiver):
    """한 판이 넣어 둔 사진 40장·영상 2개를 다른 판의 일꾼이 꺼내는지 본다."""
    log = fresh(f"{sender}-to-{receiver}")
    send(sender, log, 40, 2)
    process = worker(receiver, log)
    done = wait(log, 42, 15)
    stop(process)
    return dict(done=done, left=42 - done)


def restart(order):
    """일하는 중에 일꾼을 껐다 켠다."""
    log = fresh(f"{order}-restart")
    process = worker(order, log)
    wait_ready()
    send(order, log, 60, 3)
    stop(process)
    before, process = finished(log), worker(order, log)
    done = wait(log, 63)
    stop(process)
    return dict(done_before_restart=before, done=done)


SCENES = {
    **{f"one_video.{o}": (lambda o=o: crowd(o, 1)) for o in ("arrival", "first", "turns")},
    **{f"twenty_videos.{o}": (lambda o=o: crowd(o, 20)) for o in ("arrival", "first", "turns")},
    **{f"deploy.{o}": (lambda o=o: handover("arrival", o)) for o in ("first", "turns")},
    **{f"rollback.{o}": (lambda o=o: handover(o, "arrival")) for o in ("first", "turns")},
    "restart.first": lambda: restart("first"),
}


def scene(name):
    server = subprocess.Popen(["redis-server", "--port", PORT, "--bind", "127.0.0.1", "--save", "", "--dir", str(WORK)], stdout=subprocess.DEVNULL)
    time.sleep(1)
    try:
        return SCENES[name]()
    finally:
        server.terminate()
        server.wait(10)


def child(item):
    number, name = item
    done = subprocess.run([sys.executable, __file__, name], env=os.environ | dict(TRIAL_PORT=str(int(PORT) + number)), capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{name} 실패: {done.stderr[-300:]}")
    return name, json.loads(done.stdout)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        print(json.dumps(scene(sys.argv[1])))
    else:
        with ThreadPoolExecutor(4) as pool:
            out = dict(pool.map(child, enumerate(SCENES)))
        print(json.dumps(dict(tag="[TEST]", scale="1/10", concurrency=4, scenes=out), ensure_ascii=False, indent=1))
