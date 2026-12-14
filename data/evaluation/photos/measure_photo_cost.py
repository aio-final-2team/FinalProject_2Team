"""가상 사진 전용. prepare → local/server, 유료 호출은 activity에서만 해요. 시간은 초예요."""

import argparse
from contextlib import redirect_stdout
from datetime import date
from hashlib import sha256
import io
import json
import logging
import os
from pathlib import Path
import random
import resource
from statistics import median
from time import perf_counter, process_time, sleep
from unittest.mock import patch
from uuid import UUID

# manifest 순서에서 seed 0으로 뽑은 사진별 SHA-256을 이어 다시 해시해요.
SAMPLE = "8ea35b590c293ad08db7238ccddedd60ac999184fcd215a2c88689647de202d7"
COUNTS = {"group": 6, "small_group": 6, "solo": 4, "class_wide": 4}


def log(**values):
    print("[TEST]", json.dumps(values, ensure_ascii=False), flush=True)


def prepare(folder, model):
    from agents.photos import faces
    import numpy as np

    root = faces.FIXTURE_DIR
    manifest = json.loads((root / "manifest.json").read_text())
    rng = random.Random(0)
    rows = []
    folder.mkdir(parents=True, exist_ok=True)
    for kind, n in COUNTS.items():
        for p in rng.sample([p for p in manifest["photos"] if p["kind"] == kind], n):
            data = (root / p["file"]).read_bytes()
            (folder / Path(p["file"]).name).write_bytes(data)
            rows.append(dict(file=p["file"], kind=kind, truth=[c["key"] for c in p["children"]]))
    (folder / "sample.json").write_text(json.dumps(rows))

    # 확인 독사진 0장. 두 모델의 특징 공간이 달라서 정면·옆모습도 각각 추출해요.
    gallery = {}
    for child in manifest["children"]:
        key = child["key"]
        refs = []
        for side in ("front", "side"):
            found = faces.detect((root / f"faces/{key}_{side}.jpg").read_bytes())
            if found:
                refs.append(max(found, key=lambda f: (f.box[2]-f.box[0]) * (f.box[3]-f.box[1])).emb)
        if not refs:
            raise ValueError(key)
        gallery[key] = np.asarray(refs, dtype="<f4")
    np.savez(folder / f"{model}.npz", **gallery)
    log(children=len(gallery), refs=sum(map(len, gallery.values())))


def sample(folder):
    rows = json.loads((folder / "sample.json").read_text())
    for p in rows:
        p["path"] = (folder / Path(p["file"]).name).resolve()
        p["data"] = p["path"].read_bytes()
    digest = sha256(b"".join(sha256(p["data"]).digest() for p in rows)).hexdigest()
    if digest != SAMPLE:
        raise ValueError("고정 가상 사진 20장만 허용해요.")
    log(sample=digest, total_bytes=sum(len(p["data"]) for p in rows))
    return rows


def local_model(root, name):
    import cv2
    import onnxruntime as ort
    from insightface.app import FaceAnalysis

    cv2.setNumThreads(1)
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    init = ort.InferenceSession.__init__

    def one_thread(self, path, **kwargs):
        init(self, path, sess_options=options, **kwargs)

    with patch.object(ort.InferenceSession, "__init__", one_thread):
        model = FaceAnalysis(name=name, root=root, allowed_modules=["detection", "recognition"],
                             providers=["CPUExecutionProvider"])
        model.prepare(ctx_id=-1, det_size=(640, 640))
    return model


def load(args):
    from agents.photos import faces

    local = args.mode != "server"
    if local:
        os.environ["PHOTO_AI_BACKEND"] = "insightface"
    root = str(args.root) if local else os.environ.get("PHOTO_MODEL_DIR", "/opt/insightface")
    files = sorted((Path(root) / "models" / args.model).glob("*.onnx"))
    if len(files) != 2 or os.environ.get("PHOTO_AI_BACKEND") != "insightface":
        raise ValueError("검출·인식 모델과 백엔드를 확인해 주세요.")
    start, cpu = perf_counter(), process_time()
    with redirect_stdout(io.StringIO()):
        model = local_model(root, args.model) if local else faces._model(root)
    if local:
        faces._model = lambda _: model  # 이 측정 프로세스의 모델 선택만 바꿔요.
    threads = {k: v.session.get_session_options().intra_op_num_threads for k, v in model.models.items()}
    if local and set(threads.values()) != {1}:
        raise RuntimeError("단일 스레드 설정 실패")
    log(model=args.model, load=perf_counter()-start, load_cpu=process_time()-cpu, intra=threads,
        nice=os.nice(0), models={p.name: p.stat().st_size for p in files})
    return model


def timed(obj, method, key, times):
    original = getattr(obj, method)

    def measure(*args, **kwargs):
        start = perf_counter()
        result = original(*args, **kwargs)
        times[key] = times.get(key, 0) + perf_counter() - start
        return result

    setattr(obj, method, measure)


def benchmark(folder, name, model):
    import numpy as np
    from agents.photos import org_model, quality
    from app.core import class_photos as rules

    rows = sample(folder)
    with np.load(folder / f"{name}.npz") as saved:
        gallery = {key: list(saved[key].astype(float)) for key in saved.files}
    children = {key: {"classroom_id": "all"} for key in gallery}
    refs = [dict(child_id=k, embedding=rules.pack(e)) for k in gallery for e in gallery[k]]
    start, cpu = perf_counter(), process_time()
    org_model.get_model("evaluation", gallery)
    log(train=perf_counter()-start, train_cpu=process_time()-cpu, children=len(children), refs=len(refs))

    times = {}
    timed(quality, "blur_score", "blur", times)
    timed(model.det_model, "detect", "detect", times)
    timed(model.models["recognition"], "get", "embed", times)
    timed(rules, "decide", "match", times)
    runs = []
    for run in range(1, 4):
        batch = []
        for p in rows:
            times.clear()
            photo = dict(id=p["file"], org_id="evaluation", classroom_id="all")
            start, cpu = perf_counter(), process_time()
            score, faces = rules.analyze(photo, p["data"], refs, children, children)
            times.update(wall=perf_counter()-start, cpu=process_time()-cpu)
            times.setdefault("embed", 0)
            tags = {f["child_id"] for f in faces if f["decision"] == "auto"}
            truth = set(p["truth"])
            record = dict(file=p["file"], size=len(p["data"]), faces=len(faces), auto=len(tags),
                          blurry=score < quality.BLUR_THRESHOLD, rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
            if p["kind"] != "class_wide":
                record.update(hit=len(tags & truth), truth=len(truth), wrong=len(tags - truth))
            log(run=run, **record, **times)
            batch.append(times.copy())
        totals = {k: sum(row[k] for row in batch) for k in times}
        runs.append(totals)
        log(batch=run, **totals)
        if run < 3:
            sleep(2)
    log(median20={k: median(r[k] for r in runs) for k in times},
        max_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def activity(folder):
    from app.core import note_activities as notes
    from openai.resources.chat.completions import Completions

    if os.environ.get("PHOTO_ACTIVITY_PROVIDER") != "openai":
        raise ValueError("공급자를 확인해 주세요.")
    rows = sample(folder)
    create = Completions.create
    logging.disable(logging.CRITICAL)

    def capture(stats, client, *args, **kwargs):
        response = create(client, *args, **kwargs)
        usage = response.usage
        details = usage.prompt_tokens_details
        stats.update(model=response.model, input=usage.prompt_tokens, output=usage.completion_tokens,
                     details=details.model_dump() if details else {})
        return response

    # 사진 저장소·DB 없이 가상 파일의 절대경로만 넘겨요. 추적·본문 출력은 꺼요.
    with patch.object(notes.llm, "tracing_on", return_value=False):
        for i in (0, 3, 6, 12, 16):
            p, stats = rows[i], {}
            key = UUID(int=i+1)
            body = notes.ActivitySuggestIn(note_date=date(2026, 12, 14), photo_ids=[key])
            photo = dict(id=key, storage_path=str(p["path"]))
            def measured(client, *args, _stats=stats, **kwargs):
                return capture(_stats, client, *args, **kwargs)

            start = perf_counter()
            try:
                with patch.object(Completions, "create", measured):
                    notes.suggest(body, [photo], [], [])
                status = "ok"
            except Exception as exc:
                status = getattr(exc, "code", type(exc).__name__)
            log(file=p["file"], status=status, wall=perf_counter()-start, **stats)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "local", "server", "activity"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--model", choices=["buffalo_l", "buffalo_s"], default="buffalo_l")
    parser.add_argument("--root", type=Path, default=Path.home() / "tmp/yc_photocost")
    args = parser.parse_args()
    if args.mode == "activity":
        return activity(args.folder)
    if args.mode == "server" and args.model != "buffalo_l":
        parser.error("서버는 buffalo_l만 사용해요.")
    if args.mode != "server":
        os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
        for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
            os.environ[key] = "1"
    model = load(args)
    if args.mode == "prepare":
        prepare(args.folder, args.model)
    else:
        benchmark(args.folder, args.model, model)


if __name__ == "__main__":
    main()
