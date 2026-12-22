"""[TEST] 로컬 QA tw 반 사진 20장과 시드 앨범 성장 영상 1건. 저장소 루트에서 실행."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
import sys
import time
from uuid import UUID, uuid4

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import load


def photos():
    root = Path("data/fixtures/virtual_photos")
    rows = json.loads((root / "manifest.json").read_text())["photos"]
    rng = random.Random(0)
    files = [root / p["file"] for kind, n in (("group", 6), ("small_group", 6), ("solo", 4), ("class_wide", 4))
             for p in rng.sample([r for r in rows if r["kind"] == kind], n)]
    data = [f.read_bytes() for f in files]
    digest = sha256(b"".join(sha256(blob).digest() for blob in data)).hexdigest()
    assert digest == "8ea35b590c293ad08db7238ccddedd60ac999184fcd215a2c88689647de202d7"
    return digest, [("files", (f.name, blob, "image/jpeg")) for f, blob in zip(files, data)]


def auth(name, role):
    pw = load.run("docker", "exec", load.containers["api"], "printenv", "QA_PASSWORD")
    user = load.http("auth/login", dict(login_id=name, password=pw))[1]
    assert user["user"]["org_id"] == load.ORG and user["user"]["role"] == role
    return user["access_token"]


def work(start):
    def elapsed():
        return round(time.monotonic() - start, 3)

    headers = {"Authorization": "Bearer " + director, "X-Request-ID": "[TEST] " + str(uuid4())}
    url = load.base + f"/api/v1/classrooms/{room}/class-photos?taken_on=2026-12-16"
    reply = requests.post(url, files=files, headers=headers, timeout=120)
    assert reply.status_code == 201, reply.status_code
    ids = {UUID(p["id"]) for p in reply.json()["items"]}
    assert len(ids) == 20
    out = dict(upload_http=reply.status_code, upload_s=elapsed(), count=len(ids), sha256=digest)
    selected = ",".join(f"'{key}'" for key in ids)
    while elapsed() < 900:
        ready, blurry, faces = map(int, load.sql(f"""SELECT count(*) FILTER (WHERE status='ready'),
            count(*) FILTER (WHERE status='blurry'), (SELECT count(*) FROM class_photo_faces
            WHERE org_id='{load.ORG}' AND photo_id IN ({selected})) FROM class_photos
            WHERE org_id='{load.ORG}' AND id IN ({selected})""").split("|"))
        if ready + blurry == 20:
            break
        time.sleep(1)
    assert ready + blurry == 20 and faces > 0
    out.update(ready=ready, blurry=blurry, faces=faces, photos_done_s=elapsed())
    print("[TEST] photos", out, file=sys.stderr, flush=True)
    status, video, _ = load.http(f"children/{child}/growth-videos", {}, parent)
    assert status == 202 and video["status"] == "queued"
    key = UUID(video["id"])
    out.update(video_http=status, video_queued_s=elapsed())
    while elapsed() - out["video_queued_s"] < 240:
        video = load.http(f"growth-videos/{key}", None, parent)[1]
        if video["status"] not in ("queued", "running"):
            break
        time.sleep(1)
    assert video["status"] == "done", video["status"]
    out.update(video=video["status"], video_done_s=elapsed(), video_bytes=video["size_bytes"],
               sources=int(load.sql(f"SELECT cardinality(photo_ids) FROM growth_videos WHERE id='{key}'")))
    mp4 = requests.get(load.base + f"/api/v1/growth-videos/{key}/file", timeout=30,
                       headers={"Authorization": "Bearer " + parent, "X-Request-ID": "[TEST] " + str(uuid4())})
    assert mp4.status_code == 200 and mp4.content[4:8] == b"ftyp" and len(mp4.content) == video["size_bytes"]
    return out | dict(mp4_http=mp4.status_code, mp4_verified=True)


def tasks(service):
    log = subprocess.check_output(["docker", "logs", load.containers[service]], stderr=subprocess.STDOUT)
    return {k: sum(f"Task yuchion.{k}[".encode() in line and b"] succeeded" in line for line in log.splitlines())
            for k in ("request_agent", "class_photo", "growth_video")}


if __name__ == "__main__":
    load.connect(True)
    assert "worker-media" in load.containers
    digest, files = photos()
    name, child, room = load.sql(f"""SELECT u.login_id,c.id,c.classroom_id FROM users u
        JOIN child_guardians g ON g.user_id=u.id JOIN children c ON c.id=g.child_id
        JOIN feed_photo_children f ON f.child_id=c.id WHERE u.org_id='{load.ORG}' AND u.role='parent'
        AND u.is_active GROUP BY u.login_id,c.id ORDER BY count(*) DESC,u.login_id,c.id LIMIT 1""").split("|")
    parent = auth(name, "parent")
    director = auth(load.sql(f"""SELECT login_id FROM users WHERE org_id='{load.ORG}' AND role='director'
                                 AND is_active ORDER BY login_id LIMIT 1"""), "director")
    out = dict(tag="[TEST]", before=load.inspect(), started=load.now())
    start = time.monotonic() + 10
    samples, stop = [], None
    with ThreadPoolExecutor(8) as pool:
        for tick in range(-10, 1200):
            time.sleep(max(0, start + tick - time.monotonic()))
            samples.append(pool.submit(load.sample, tick, start))
            if tick == 0:
                job = pool.submit(work, start)
            if tick > 0 and job.done() and stop is None:
                out.update(job.result())
                stop = tick + 30
            if tick == stop:
                break
        assert stop is not None
        out.update(finished=load.now(), after=load.inspect())
    out["samples"] = [s.result() for s in samples]
    out["logs"] = {k: load.logs(k, out["started"], out["finished"]) for k in ("api", "worker", "worker-media")}
    out["tasks_since_boot"] = {k: tasks(k) for k in ("worker", "worker-media")}
    print(json.dumps(out))
