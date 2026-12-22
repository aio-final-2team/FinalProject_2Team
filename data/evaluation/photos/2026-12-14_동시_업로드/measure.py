"""[TEST] 전용 시험 DB에서 가상 사진 6반 × 20장을 한 자리로 처리해요."""

from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
import os
import random
from time import perf_counter
from uuid import UUID

import cv2
import onnxruntime as ort
from sqlalchemy import text

from agents.photos import faces
from app.core import media
from app.mock import seed
from app.modules.photos import class_photos

SAMPLE = "8ea35b590c293ad08db7238ccddedd60ac999184fcd215a2c88689647de202d7"


def log(**values):
    print("[TEST]", json.dumps(values, ensure_ascii=False), flush=True)


def warm_up(monkeypatch):
    assert len(os.sched_getaffinity(0)) == 1 and os.nice(0) == 10
    assert all(os.environ[k] == "1" for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"))
    assert os.environ["PHOTO_AI_BACKEND"] == "insightface"
    cv2.setNumThreads(1)
    init = ort.InferenceSession.__init__
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1

    def single(self, path, **kwargs):
        init(self, path, sess_options=options, **kwargs)

    monkeypatch.setattr(ort.InferenceSession, "__init__", single)
    start = perf_counter()
    with redirect_stdout(io.StringIO()):
        model = faces._model(os.environ["PHOTO_MODEL_DIR"])
    threads = {k: v.session.get_session_options() for k, v in model.models.items()}
    assert set(threads) == {"recognition", "detection"}
    assert all(t.intra_op_num_threads == t.inter_op_num_threads == 1 for t in threads.values())
    log(model="buffalo_l", load=perf_counter()-start, cpu=list(os.sched_getaffinity(0)), nice=os.nice(0), threads=1)


def enqueue(db):
    root = faces.FIXTURE_DIR
    photos = json.loads((root / "manifest.json").read_text())["photos"]
    rng = random.Random(0)
    sample = [root / p["file"] for kind, n in (("group", 6), ("small_group", 6), ("solo", 4), ("class_wide", 4))
              for p in rng.sample([p for p in photos if p["kind"] == kind], n)]
    digest = sha256(b"".join(sha256(path.read_bytes()).digest() for path in sample)).hexdigest()
    assert digest == SAMPLE
    log(sample=digest, files=[path.name for path in sample])
    with db.begin() as conn:
        for room in range(6):
            classroom = conn.scalar(text("""INSERT INTO classrooms(org_id,name,school_year)
                VALUES (:org,:name,2026) RETURNING id"""), {"org": seed.ORG, "name": f"[TEST] {room+1}"})
            for i, path in enumerate(sample):
                data = path.read_bytes()
                seq = room*20 + i+1
                metadata = media.inspect(data)
                conn.execute(text("""INSERT INTO class_photos
                    (id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,created_at)
                    VALUES (:id,:org,:room,:user,'2026-12-14',:path,:media_type,:size_bytes,:sha256,
                        now()-interval '6 minutes'+:seq*interval '1 millisecond')"""),
                    dict(metadata, id=UUID(int=seq), org=seed.ORG, room=classroom, user=seed.TEACHER,
                         path=media.save(data, metadata), seq=seq))


def test_measure(seeded_db, monkeypatch):
    mode = os.environ["PHOTO_ORDER"]
    if mode == "before":
        import baseline_photos as runner  # git show cb280413:apps/api/app/modules/photos/class_photos.py
    else:
        assert mode == "after"
        runner = class_photos
    log(order=mode)
    warm_up(monkeypatch)
    enqueue(seeded_db)
    analyzed, reads = [], []
    analyze, read = runner.rules.analyze, media.path

    def observe(photo, *args, **kwargs):
        analyzed.append(photo["id"].int)
        return analyze(photo, *args, **kwargs)

    def count_read(name):
        reads.append(name)
        return read(name)

    monkeypatch.setattr(runner.rules, "analyze", observe)
    monkeypatch.setattr(media, "path", count_read)
    queue = [UUID(int=i) for i in range(1, 121)]
    times = [[] for _ in range(6)]
    start = perf_counter()
    for index, job in enumerate(queue):
        count = len(analyzed)
        runner.run(job)
        elapsed = round(perf_counter()-start, 4)
        seq = analyzed[-1] if len(analyzed) > count else None
        if seq:
            times[(seq-1)//20].append(elapsed)
        log(job=job.int, photo=seq, elapsed=elapsed)
        if index == 59:
            extra = runner.pending()
            assert len(extra) == 60
            queue[index+1:index+1] = extra
            log(sweep=[p.int for p in extra], after_jobs=index+1)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM class_photos WHERE status IN ('ready','blurry')")) == 120
    assert set(analyzed) == set(range(1, 121)) and len(reads) == len(analyzed)
    expected = list(range(1, 121)) if mode == "before" else [i+20*r for i in range(1, 21) for r in range(6)]
    assert analyzed == expected
    log(order=mode, first=[t[0] for t in times], last=[t[-1] for t in times], total=max(t[-1] for t in times),
        drained=elapsed, jobs=len(queue), duplicates=sum(n-1 for n in Counter(reads).values()))
