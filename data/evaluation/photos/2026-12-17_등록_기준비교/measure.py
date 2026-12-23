"""등록 기준만 바꾼 비교예요. 실제 API 측정의 검출값은 메모리에서만 재사용해요."""
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from agents.photos import faces
from agents.photos.decide import AUTO_COSINE
from app.core import face_enrollment as rules
from app.core.class_photos import pack, unpack

HERE = Path(__file__).resolve().parent
API = HERE.parent / "2026-12-17_등록_API"
POLICIES = (
    ("current", "20장·방향 5묶음", 20, 4),
    ("fifteen", "15장·방향 3묶음 이상", 15, 3),
    ("available", "장수 기준 없이 정면 평균 + 있는 방향", 0, 0),
)


def select(rows, refs, *, min_images, min_directions):
    """정면을 별도로 두고 네 방향 중 필요한 묶음 수만 달리해요."""
    rows = [(slot, vector) for slot, value in rows if (vector := rules.unit(value)) is not None]
    centers = [v for s, v in rows if s == "center"]
    center = rules.unit(np.mean(centers, axis=0)) if centers else None
    good = [(s, v) for s, v in rows if center is not None and float(v @ center) >= rules.OUTLIER_COSINE]
    if len(good) < min_images or not any(s == "center" for s, _ in good):
        return len(good), [], "insufficient"
    groups = {}
    for slot, vector in good:
        group = -1 if slot == "center" else ((int(slot.split("-")[0]) + 1) % 12) // 3
        groups.setdefault(group, []).append(vector)
    if len(groups) - 1 < min_directions:
        return len(good), [], "directions"
    means = [rules.unit(np.mean(groups[g], axis=0)) for g in sorted(groups)]
    existing = [v for r in refs if (v := rules.unit(r)) is not None]
    if existing and not any(float(a @ b) >= AUTO_COSINE for a in existing for b in means):
        return len(good), [], "mismatch"
    return len(good), means, None


def measure(client, engine, shots_dir, output, insight_site=None):
    api = runpy.run_path(str(API / "measure.py"))
    observed = {}
    detect = faces.detect

    def observe(data):
        found = detect(data)
        observed[sha256(data).digest()] = found
        return found

    # 대역 검출값을 만들지 않아요. 실제 API가 호출한 실제 검출 결과만 관찰해요.
    with TemporaryDirectory() as temporary, patch.object(faces, "detect", observe):
        actual = api["measure"](client, engine, shots_dir, Path(temporary) / "api-recheck.json", insight_site)
    expected = json.loads((API / "results.json").read_text())
    assert actual == expected, "현재 API 결과·환경·입력 해시가 F2와 달라요"
    with redirect_stdout(StringIO()):
        old = runpy.run_path(str(api["OLD"] / "measure_enroll.py"))
    samples = {}
    for key in old["keys"]:
        rows = []
        for row in old["shots"][key]["shots"]:
            data = (Path(shots_dir) / key / row["file"]).read_bytes()
            found = observed[sha256(data).digest()]
            if len(found) == 1:
                rows.append((row["slot"].replace(":0", "-small").replace(":1", "-large"), found[0].emb))
        samples[key] = rows
    summaries = []
    for policy, label, min_images, min_directions in POLICIES:
        gallery, registrations = {}, []
        for key in old["keys"]:
            refs = [unpack(pack(v)) for v in old["refs"][key]]
            used, means, reason = select(samples[key], refs, min_images=min_images, min_directions=min_directions)
            # DB 갤러리와 같은 float32 왕복을 거쳐 분류기에 넣어요.
            gallery[key] = refs + [unpack(pack(v)) for v in means]
            registrations.append(dict(key=key, status="failed" if reason else "ready", used=used,
                                      gallery=len(gallery[key]), reason=reason))
        result = StringIO()
        with redirect_stdout(result):
            old["run"](label, gallery)
        summary = json.loads(result.getvalue().removeprefix("[TEST] "))
        if policy == "current":
            assert all(summary[k] == v for k, v in actual["api"].items() if k != "name")
            assert all(all(r[k] == v for k, v in a.items() if k != "original_shots")
                       for r, a in zip(registrations, actual["registrations"]))
        failures = Counter(r["reason"] for r in registrations if r["reason"])
        summary.update(id=policy, min_valid_images=min_images, min_direction_groups=min_directions,
                       registered=sum(r["status"] == "ready" for r in registrations),
                       failure_counts={code: failures[code] for code in ("insufficient", "directions", "mismatch", "detector_error")},
                       registrations=registrations)
        summaries.append(summary)
        print("[TEST]", json.dumps({k: v for k, v in summary.items() if k != "registrations"}, ensure_ascii=False), flush=True)
    artifact = dict(runtime=actual["runtime"], sample=actual["sample"], current_api_matches_f2=True,
                    baseline=actual["baseline"], criteria=summaries)
    serialized = json.dumps(artifact, ensure_ascii=False, indent=2) + "\n"
    for private in ("embedding", "base64", "data:image", "[TEST]-private", ".jpg", str(shots_dir)):
        assert private not in serialized
    Path(output).write_text(serialized)
    return artifact
