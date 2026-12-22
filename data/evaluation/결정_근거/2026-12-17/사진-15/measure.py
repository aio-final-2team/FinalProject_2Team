import asyncio, json, os, resource, statistics, tempfile, time
from datetime import date
from pathlib import Path
from unittest.mock import patch

sandbox = tempfile.TemporaryDirectory(dir=".")
os.environ["MEDIA_DIR"] = sandbox.name
os.environ.update(DATA_BACKEND="mock", PHOTO_AI_BACKEND="fixture")
from fastapi import BackgroundTasks, Request
from httpx import Request as Message
from app.api.routes import class_photos as route, feed
from app.core.errors import ApiError
from app.mock import store, seed

unit = 2**20
root = Path("data/fixtures/virtual_photos")
source = next(
    p["file"]
    for p in json.loads((root / "manifest.json").read_text())["photos"]
    if p["kind"] == "solo" and (root / p["file"]).stat().st_size < unit
)


def sample(mib):
    raw = media.clean((root / source).read_bytes())
    assert raw[:2] == b"\xff\xd8"
    # 저장 전 제거하는 JPEG 주석 대신 APP15에 크기만큼 빈 바이트를 넣어요.
    gap = mib * unit - len(raw)
    parts = []
    while gap:
        block = min(gap, 64000 if gap > 65537 else gap)
        parts.append(b"\xff\xef" + (block - 2).to_bytes(2, "big") + bytes(block - 4))
        gap -= block
    return raw[:2] + b"".join(parts) + raw[2:]


async def send(mode, n, size):
    data = sample(size)
    assert len(data) == size * unit
    msg = Message(
        "POST",
        "http://test/",
        files=[("files", (f"{i}.jpg", data, "image/jpeg")) for i in range(n)],
        data={"body": "[TEST]"} if mode == "feed" else {},
    )
    chunks = iter(msg.stream)

    async def receive():
        body = next(chunks, None)
        return {"type": "http.request", "body": body or b"", "more_body": body is not None}

    req = Request({"type": "http", "method": "POST", "headers": msg.headers.raw, "app": None}, receive)
    req.scope["headers"] = [(k.lower(), v) for k, v in msg.headers.raw]
    user = store.get_user(seed.PARENT if mode == "feed" else seed.TEACHER)
    before = int(Path("/proc/self/status").read_text().split("VmRSS:")[1].split()[0]) / 1024
    load = os.getloadavg()[0]
    start = time.perf_counter()
    try:
        if mode == "feed":
            await feed.create_post(req, user, "class", seed.CLASS_STAR)
        else:
            limit = 30 if mode == "raised" else route.MAX_CLASS_PHOTOS
            with (
                patch.object(route, "MAX_CLASS_PHOTOS", limit),
                patch.object(route, "MAX_BODY", (limit * 5 + 1) * unit),
            ):
                await route.upload(seed.CLASS_STAR, date(2026, 12, 17), req, BackgroundTasks(), user)
        status = 201
    except ApiError as e:
        status = e.status
    elapsed = time.perf_counter() - start
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    saved_sizes = [p.stat().st_size for p in media.path("mock").glob("*.jpg")]
    saved = len(saved_sizes)
    assert all(actual == size * unit for actual in saved_sizes)
    assert (status == 201) == (mode == "raised" or n <= (10 if mode == "feed" else 20))
    assert saved == (n if status == 201 else 0)
    return dict(
        mode=mode,
        count=n,
        mib=size,
        status=status,
        saved=saved,
        elapsed=elapsed,
        rss_before=before,
        rss_peak=peak,
        load1=load,
        saved_bytes=sum(saved_sizes),
    )


assert (
    route.MAX_CLASS_PHOTOS == 20
    and route.MAX_BODY == 101 * unit
    and feed.MAX_PHOTOS == 10
    and feed.MAX_POST_BYTES == 51 * unit
)
rows, summary = [], []
settings = [
    (mode, n, m)
    for mode in ("class", "feed", "raised")
    for n in (5, 10, 20, 30)
    for m in (2, 5)
    if mode != "raised" or n == 30
]
with tempfile.TemporaryDirectory(dir=".") as base:
    # 임시 저장소에서만 시험 반을 초기화해요.
    from app.core import media
    from dataclasses import replace

    media.settings = replace(media.settings, media_dir=base)
    store.reset()
    for i in range(5):
        for mode, n, m in settings[i * 3 :] + settings[: i * 3]:
            with tempfile.TemporaryDirectory(dir=base) as folder:
                path = Path(folder) / "result.json"
                pid = os.fork()
                if pid == 0:
                    import traceback

                    try:
                        tempfile.tempdir = str(Path(folder).resolve())
                        media.settings = replace(media.settings, media_dir=folder)
                        row = asyncio.run(send(mode, n, m))
                        path.write_text(json.dumps(dict(trial=i + 1, **row)))
                        os._exit(0)
                    except BaseException:
                        traceback.print_exc()
                        os._exit(1)
                assert os.waitpid(pid, 0)[1] == 0
                row = json.loads(path.read_text())
                rows.append(row)
                print("[TEST]", row, flush=True)
for mode, n, m in settings:
    batch = [r for r in rows if (r["mode"], r["count"], r["mib"]) == (mode, n, m)]
    assert len(batch) == 5 and len({r["status"] for r in batch}) == 1
    summary.append(
        dict(
            mode=mode,
            count=n,
            mib=m,
            status=batch[0]["status"],
            **{k: statistics.median(r[k] for r in batch) for k in ("elapsed", "rss_peak", "rss_before")},
        )
    )
Path(__file__).with_name("results.json").write_text(
    json.dumps(dict(commit="ad2958df", source=source, summary=summary, rows=rows), indent=2) + "\n"
)
