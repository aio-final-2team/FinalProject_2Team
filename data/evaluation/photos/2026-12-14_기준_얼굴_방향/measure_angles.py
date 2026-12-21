"""가상 사진의 고정 특징값으로 기준 얼굴 선택 방법을 비교한다."""

import json
from math import dist
from pathlib import Path
import random
import sys
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageOps

from agents.photos import eval_faces, org_model
from agents.photos.faces import DET_SCORE, FIXTURE_DIR, fixture_faces, fixture_photos

CACHE = Path(__file__).with_name("face_poses.json")


def iou(a, b):
    def area(x):
        return max(0, x[2] - x[0]) * max(0, x[3] - x[1])

    overlap = area([*np.maximum(a[:2], b[:2]), *np.minimum(a[2:], b[2:4])])
    return overlap / (area(a) + area(b) - overlap)


def detect_once(model):
    import cv2
    import onnxruntime as ort
    from insightface.model_zoo.retinaface import RetinaFace

    cv2.setNumThreads(1)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    session = ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
    detector = RetinaFace(session=session)
    poses, extra = [], 0
    for photo in fixture_photos().values():
        name = photo["file"]
        root = FIXTURE_DIR.parent / "kg-demo-01" if name.startswith("profile_photos/") else FIXTURE_DIR
        with Image.open(root / name) as image:
            pixels = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))[:, :, ::-1].copy()
        boxes, points = detector.detect(pixels, input_size=(640, 640))
        available = {i for i, box in enumerate(boxes) if box[4] >= DET_SCORE}
        for face in photo["faces"]:
            box = face["box"]
            score, idx = max(((iou(box, boxes[i]), i) for i in available), default=(0, None))
            row = dict(file=name, box=box, iou=round(float(score), 6), yaw=None, pitch=None)
            if score >= 0.5:
                available.remove(idx)
                left, right, nose, a, b = points[idx].astype(float)
                eye, mouth = (left + right) / 2, (a + b) / 2
                row.update(yaw=(nose[0] - eye[0]) / dist(left, right),
                           pitch=(nose[1] - eye[1]) / (mouth[1] - eye[1]))
            poses.append(row)
        extra += len(available)
    rows = ",\n".join(json.dumps(row, allow_nan=False) for row in poses)
    CACHE.write_text(f'{{"photos": {len(fixture_photos())}, "extra": {extra}, "faces": [\n{rows}\n]}}\n')


def report(*args):
    print("[TEST]", *args, flush=True)


def directions(samples, refs, train, pose):
    from itertools import permutations

    rows, disagreements = [], 0
    for photo, faces, tags in samples:
        keys = [c["key"] for c in photo["children"]]

        def assignment(gallery):
            scores = [np.max(np.array(gallery[k]) @ np.array([f.emb for f in faces]).T, axis=0) for k in keys]
            return max(permutations(range(len(faces)), len(keys)), key=lambda p: sum(s[i] for s, i in zip(scores, p)))

        indices = assignment(refs)
        disagreements += sum(i != j for i, j in zip(indices, assignment(train)))
        for key, index in zip(keys, indices):
            point = pose(faces[index].emb)
            gap = min(dist(point, pose(e)) for e in refs[key])
            rows.append((photo["kind"] == "blurry", key in tags, *point, gap))
    report("assignment_disagreements", disagreements, "of", len(rows))
    for group, subset in (("scene", [r for r in rows if not r[0]]), ("blur", [r for r in rows if r[0]]), ("all", rows)):
        for hit in (True, False):
            values = np.array([r[2:] for r in subset if r[1] == hit])
            values = np.column_stack((values, abs(values[:, 0])))
            report(group, "hit" if hit else "miss", len(values), "quartiles(yaw,pitch,gap,abs_yaw)",
                   np.quantile(values, [0.25, 0.5, 0.75], axis=0).round(4).tolist())
        for lo, hi in zip((0, .1, .2, .3, .4), (.1, .2, .3, .4, float("inf"))):
            hits = [r[1] for r in subset if lo <= r[-1] < hi]
            report(group, lo, hi, sum(hits), len(hits))


def selections(refs, train, pose):
    for count in (1, 3):
        diverse, front = {}, {}
        for key, pool in train.items():
            chosen = []
            remaining = pool.copy()
            while remaining and len(chosen) < count:
                def gap(i):
                    return min(dist(pose(remaining[i]), pose(e)) for e in refs[key] + chosen)
                chosen.append(remaining.pop(max(range(len(remaining)), key=gap)))
            diverse[key] = chosen
            front[key] = sorted(pool, key=lambda e: dist(pose(e), pose(refs[key][0])))[:count]
        yield f"C{count}", diverse
        yield f"D{count}", front
        for seed in range(10):
            rng = random.Random(seed)
            yield f"B{count}.{seed}", {k: rng.sample(p, min(count, len(p))) for k, p in train.items()}


def measure():
    cache = json.loads(CACHE.read_text())
    rows = cache["faces"]
    missing = sum(r["yaw"] is None for r in rows)
    report("photos faces unmatched extra min_iou", cache["photos"], len(rows), missing, cache["extra"],
           min(r["iou"] for r in rows))
    assert not missing and not cache["extra"]
    positions = {(r["file"], tuple(r["box"])): (r["yaw"], r["pitch"]) for r in rows}
    photos, points = {}, {}
    for photo in json.loads((FIXTURE_DIR / "manifest.json").read_text())["photos"]:
        for face in fixture_faces((FIXTURE_DIR / photo["file"]).read_bytes()):
            assert face.emb.tobytes() not in photos
            photos[face.emb.tobytes()] = photo
            points[face.emb.tobytes()] = positions[photo["file"], tuple(face.box)]

    def pose(emb):
        return points[emb.tobytes()]

    decide = eval_faces.decide
    refs, train, samples = {}, {}, []

    def observe(faces, org, gallery, *args):
        result = decide(faces, org, gallery, *args)
        if not refs:
            refs.update(gallery)
        if sum(map(len, gallery.values())) > sum(map(len, refs.values())) + sum(map(len, train.values())):
            train.update({k: v[len(refs[k]):] for k, v in gallery.items()})
        if faces and all(len(v) == len(refs[k]) for k, v in gallery.items()):
            photo = photos[faces[0].emb.tobytes()]
            if photo["children"]:
                samples.append((photo, faces, {r["child_id"] for r in result if r["decision"] == "auto"}))
        return result

    with patch.object(eval_faces, "decide", observe):
        baseline = eval_faces.evaluate()
    report("baseline", baseline)
    assert len(samples) > 0 and all(r["test_photos"] == 133 for r in baseline)
    report("pool", {k: len(v) for k, v in train.items()})
    directions(samples, refs, train, pose)
    jobs = dict(selections(refs, train, pose))
    selected = {name: {e.tobytes() for pool in add.values() for e in pool} for name, add in jobs.items()}
    for name, chosen in selected.items():
        report(name, "added C_overlap D_overlap", len(chosen),
               *(len(chosen & selected[m + name[1]]) for m in "CD"))

    # 기존 evaluate()가 집계하는 네 조건에 갤러리만 교체해 같은 시험·판정·집계를 쓴다.
    assert len(jobs) % len(baseline) == 0
    results = {}
    names = iter(jobs)
    for _ in range(len(jobs) // len(baseline)):
        batch = {r["confirmed_per_child"]: next(names) for r in baseline}
        galleries = {n: {k: refs[k] + jobs[label][k] for k in refs} for n, label in batch.items()}

        def substitute(faces, org, gallery, *args):
            count = max(len(v) - len(refs[k]) for k, v in gallery.items())
            return decide(faces, org, galleries[count], *args)

        org_model.forget("evaluation")
        with patch.object(eval_faces, "decide", substitute):
            for row in eval_faces.evaluate():
                label = batch[row.pop("confirmed_per_child")]
                report(label, row)
                results[label] = row
    for count in (1, 3):
        labels = [f"B{count}.{seed}" for seed in range(10)]
        metrics = {k: [results[label][k] for label in labels] for k in results[labels[0]]}
        for method in "CD":
            metrics[method + "_overlap"] = [len(selected[label] & selected[f"{method}{count}"]) for label in labels]
        for metric, values in metrics.items():
            report(f"B{count}", metric, "mean min max", sum(values) / len(values), min(values), max(values))


if __name__ == "__main__":
    if not CACHE.exists():
        detect_once(sys.argv[1])
    measure()
