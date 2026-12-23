"""저장된 등록 표본으로 방향 평균의 최대 코사인을 재요. 모델은 실행하지 않아요."""
import base64
import json
from pathlib import Path

import numpy as np

from app.core import face_enrollment as rules

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "2026-12-14_얼굴_등록_영상/enroll_shots.json"


def measure():
    rows = []
    for key, sample in json.loads(SOURCE.read_text())["kids"].items():
        faces = [(r["slot"], rules.unit(np.frombuffer(base64.b64decode(r["emb"]), dtype="<f2")))
                 for r in sample["shots"] if "emb" in r]
        center = rules.unit(np.mean([v for s, v in faces if s == "center"], axis=0))
        good = [(s, v) for s, v in faces if float(v @ center) >= rules.OUTLIER_COSINE]
        groups = {}
        for slot, emb in good:
            group = -1 if slot == "center" else ((int(slot.split(":")[0]) + 1) % 12) // 3
            groups.setdefault(group, []).append(emb)
        means = [rules.unit(np.mean(values, axis=0)) for values in groups.values()]
        maximum = max(float(a @ b) for i, a in enumerate(means) for b in means[i + 1:])
        rows.append(dict(key=key, used=len(good), groups=len(groups), max_cosine=maximum,
                         previously_ready=len(good) >= 20 and len(groups) == 5))
    return dict(source=SOURCE.relative_to(HERE.parents[3]).as_posix(), threshold=rules.DIRECTION_COSINE,
                registrations=rows, rejected_by_similarity=sum(r["max_cosine"] >= rules.DIRECTION_COSINE for r in rows))


if __name__ == "__main__":
    (HERE / "direction_similarity.json").write_text(json.dumps(measure(), ensure_ascii=False, indent=2) + "\n")
