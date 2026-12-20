"""실제 등록 API로 장수·방향 하한과 같은 아이의 방향 제거를 비교해요."""
from collections import Counter
from contextlib import redirect_stdout
from difflib import unified_diff
from io import StringIO
import inspect
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from sqlalchemy import text

from agents.photos.decide import decide
from app.core import face_enrollment as rules
from app.core.class_photos import unpack

HERE = Path(__file__).resolve().parent
API = HERE.parent / "2026-12-17_등록_API"
COMMON = {"C4-01", "C4-03", "C4-05", "C4-09", "C4-15", "C4-18"}


def evaluate(old, gallery, name, common=None):
    fields = ("scene_hit", "scene_total", "blur_hit", "blur_total", "wrong", "tags", "unknown_tags")
    counts = dict.fromkeys(fields, 0)
    for file in old["test"]:
        photo = old["photos"][file]
        truth = {c["key"] for c in photo["children"]}
        tags = {r["child_id"] for r in decide(old["faces"][file], name, gallery, old["keys"], old["keys"])
                if r["decision"] == "auto"}
        if common is not None:
            truth, tags = truth & common, tags & common
        if photo["kind"] in ("solo", "small_group", "group", "blurry"):
            kind = "blur" if photo["kind"] == "blurry" else "scene"
            counts[kind + "_hit"] += len(tags & truth)
            counts[kind + "_total"] += len(truth)
        counts["wrong"] += len(tags - truth)
        counts["tags"] += len(tags)
        counts["unknown_tags"] += len(tags) if photo["kind"] == "unknown_kids" else 0
    return counts


def measure(client, engine, shots_dir, output, insight_site=None):
    if insight_site:
        sys.path.append(str(insight_site))
    api = runpy.run_path(str(API / "measure.py"))
    api_source = (API / "measure.py").read_text()
    original = rules.extract
    source = inspect.getsource(original)
    assert source.count("len(good) < 20") == source.count("len(groups) != 5") == 1
    # 정면 필수이고 가능한 그룹 수는 1~5라 !=5와 <5는 동치예요.
    assert all((n != 5) == (n < 5) for n in range(1, 6))
    normalized = source.replace("len(groups) != 5", "len(groups) < 5")
    with redirect_stdout(StringIO()):
        old = runpy.run_path(str(api["OLD"] / "measure_enroll.py"))
    manifest = json.loads((old["FIXTURE_DIR"] / "manifest.json").read_text())
    ids = {c["child_id"]: c["key"] for c in manifest["children"]}

    def read_gallery():
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT child_id,embedding FROM face_gallery ORDER BY id")).all()
        gallery = {key: [] for key in old["keys"]}
        for child, vector in rows:
            if str(child) in ids:
                gallery[ids[str(child)]].append(unpack(vector))
        return gallery

    def other_rows():
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT * FROM face_gallery ORDER BY id")).mappings().all()
        return [dict(row) for row in rows if ids.get(str(row["child_id"])) not in COMMON]

    policies, isolated, diffs = {}, {}, {}
    baseline_gallery = baseline_others = None

    def run(minimum, directions, removed=None):
        label = f"{minimum}/{directions}" if removed is None else f"remove-{removed}"
        variant = normalized.replace("len(good) < 20", f"len(good) < {minimum}").replace(
            "len(groups) < 5", f"len(groups) < {directions + 1}")
        namespace = dict(original.__globals__)
        exec(compile(variant, "<measurement-extract>", "exec"), namespace)
        selected = original if label == "20/4" else namespace["extract"]
        diffs[label] = "" if label == "20/4" else "".join(unified_diff(
            source.splitlines(True), variant.splitlines(True), fromfile="product.extract", tofile=label))
        replay_source = api_source.replace(
            '(5 if state["status"] == "ready" else 0)',
            '((len(current) - 2) if state["status"] == "ready" else 0)')
        replay = dict(__file__=str(API / "measure.py"))
        if removed is not None:
            assert baseline_others == other_rows()
            # 나머지 아이는 요청하지 않으며 기준판의 갤러리로 전체 평가를 해요.
            assert replay_source.count('for key in old["keys"]:') == 1
            replay_source = replay_source.replace('gallery, reports, digest = {}, [], sha256()',
                                                  'gallery, reports, digest = baseline_gallery.copy(), [], sha256()')
            replay_source = replay_source.replace('for key in old["keys"]:',
                                                  'for key in old["keys"]:\n        if key not in common:\n            continue')
            assert replay_source.count('images.append(data)') == 1
            replay_source = replay_source.replace('images.append(data)',
                'images.append(blank.getvalue() if slot != "center" and '
                '((int(slot.split("-")[0]) + 1) % 12) // 3 == removed else data)')
            replay.update(baseline_gallery=baseline_gallery, common=COMMON, removed=removed)
        exec(compile(replay_source, "<measurement-replay>", "exec"), replay)
        duplicates = []

        def tracer(frame, event, arg):
            if frame.f_code is selected.__code__ and event == "return" and arg[2] == "directions":
                duplicates.append("means" in frame.f_locals)
            return tracer

        def observed(slots, images, active=None):
            previous = sys.gettrace()
            sys.settrace(tracer)
            try:
                return selected(slots, images, active)
            finally:
                sys.settrace(previous)

        with TemporaryDirectory() as temporary, patch.object(rules, "extract", observed):
            actual = (api["measure"] if label == "20/4" else replay["measure"])(
                client, engine, shots_dir, Path(temporary) / "api.json", insight_site)
        if label == "20/4":
            assert actual == json.loads((API / "results.json").read_text()), "20/4 재현이 일치하지 않아요"
            print("[TEST] 20/4 actual == existing results.json: PASS", flush=True)
        gallery = read_gallery()
        counts = evaluate(old, gallery, "floor-all-" + label)
        assert all(counts[k] == actual["api"][k] for k in counts)
        actual["common"] = evaluate(old, gallery, "floor-common-" + label, COMMON)
        assert (actual["common"]["scene_total"], actual["common"]["blur_total"]) == (68, 14)
        registrations = actual["registrations"]
        failures = Counter(r["reason"] for r in registrations if r["reason"])
        actual.update(registered=sum(r["status"] == "ready" for r in registrations),
                      duplicate_rejections=sum(duplicates),
                      failure_counts=dict(images=failures["insufficient"],
                                          directions=failures["directions"] - sum(duplicates),
                                          duplicate=sum(duplicates),
                                          other=sum(v for k, v in failures.items() if k not in ("insufficient", "directions"))),
                      gallery_mean_exact=sum(len(v) for v in gallery.values()) / len(gallery))
        if removed is not None:
            assert baseline_others == other_rows(), "다른 아이의 갤러리가 달라요"
            assert {r["key"] for r in registrations} == COMMON
            assert all(len(gallery[k]) == len(baseline_gallery[k]) and
                       all(np.array_equal(a, b) for a, b in zip(gallery[k], baseline_gallery[k]))
                       for k in gallery if k not in COMMON)
            actual.update(removed_direction=removed, other_gallery_unchanged=True,
                          failed_keys=[r["key"] for r in registrations if r["status"] != "ready"])
        print("[TEST] completed", label, actual["common"], flush=True)
        return actual, gallery

    policies["20/4"], baseline_gallery = run(20, 4)
    baseline_others = other_rows()
    baseline = policies["20/4"]["common"]
    assert {r["key"] for r in policies["20/4"]["registrations"] if r["status"] == "ready"} == COMMON
    assert baseline == dict(scene_hit=58, scene_total=68, blur_hit=4, blur_total=14, wrong=1, tags=63, unknown_tags=0)
    print("[TEST] common baseline 58/68, 4/14, 1/63: PASS", flush=True)
    for direction in range(4):
        isolated[str(direction)], _ = run(15, 3, direction)
    for minimum, directions in ((20, 3), (15, 4), (15, 3)):
        policies[f"{minimum}/{directions}"], _ = run(minimum, directions)
    common = set.intersection(*({r["key"] for r in v["registrations"] if r["status"] == "ready"}
                                for v in policies.values()))
    assert common == COMMON
    by_key = {label: {r["key"]: r for r in v["registrations"]} for label, v in policies.items()}
    rescued = {str(d): [dict(key=k, used=by_key[f"15/{d}"][k]["used"],
                             filled_slots=len(old["shots"][k]["shots"]),
                             empty_slots=30-len(old["shots"][k]["shots"]))
                       for k in old["keys"] if by_key[f"15/{d}"][k]["status"] == "ready"
                       and by_key[f"20/{d}"][k]["status"] != "ready"] for d in (4, 3)}
    average = {k: sum(v["common"][k] for v in isolated.values()) / 4 for k in baseline}
    delta = {k: average[k] - baseline[k] for k in baseline}
    # 장면 손실이 2건을 넘거나 흐림 적중·오탐 건수가 나빠지면 현재 기준을 유지해요.
    retain = delta["scene_hit"] < -2 or delta["blur_hit"] < 0 or delta["wrong"] > 0
    artifact = dict(baseline_assert=True, common_baseline_assert=True, common_keys=sorted(COMMON),
                    policies=policies, isolated=isolated, isolated_average=average,
                    isolated_delta=delta, retain_current=retain, rescued_by_images=rescued, variant_diff=diffs)
    serialized = json.dumps(artifact, ensure_ascii=False, indent=2) + "\n"
    for private in ("embedding", "base64", "data:image", "[TEST]-private", ".jpg", str(shots_dir)):
        assert private not in serialized
    Path(output).write_text(serialized)
    return artifact


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.core.db import get_engine
    from app.main import app

    os.environ["PHOTO_AI_BACKEND"] = "insightface"
    os.environ["PHOTO_MODEL_DIR"] = os.environ["MT_FACE_MODEL_DIR"]
    measure(TestClient(app), get_engine(), os.environ["MT_FACE_MEASURE_SHOTS"],
            HERE / "results.json", os.getenv("MT_FACE_INSIGHT_SITE"))
