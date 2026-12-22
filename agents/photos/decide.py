"""반·동의 범위 안에서만 아이를 붙이고, 애매한 얼굴은 확인 목록에 둬요."""

import numpy as np

from agents.photos import audit
from agents.photos.org_model import get_model

# 측정 방법: data/evaluation/photos/2026-11-30_원별_얼굴_찾기.md
AUTO_PROBABILITY = 0.4
AUTO_COSINE = 0.5
AMBIGUOUS_COSINE = 0.25
TOP_K = 3


def decide(faces, org_id, gallery, classroom_children, consented_children):
    model = get_model(org_id, gallery)
    eligible = set(classroom_children) & set(consented_children)
    ranked = []
    for index, face in enumerate(faces):
        probabilities = model.probabilities(face.emb)
        inside = {key: value for key, value in probabilities.items() if key in eligible}
        # 분류기는 원 전체 아이로 배워요. 반이 여럿이면 다른 반 아이들이 확률을 나눠 가져가니,
        # 그 반 아이끼리 다시 나눠 봐요. 원 전체 1등이 다른 반 아이면 다시 나누지 않고 자동으로도 붙이지 않아요.
        # 측정: data/evaluation/photos/2026-12-14_햇님반_두_반/README.md
        elsewhere = bool(probabilities) and max(probabilities, key=probabilities.get) not in eligible
        total = sum(inside.values())
        scale = 1 / total if total and not elsewhere else 1
        candidates = sorted(((key, value * scale) for key, value in inside.items()), key=lambda item: -item[1])
        audit.compare(probabilities, candidates, recalculated=scale != 1)
        ranked.append((index, face, candidates, elsewhere))
    ranked.sort(key=lambda row: -row[2][0][1] if row[2] else 0)
    used, results = set(), {}
    for index, face, candidates, elsewhere in ranked:
        candidates = [(key, value) for key, value in candidates if key not in used]
        state, child, cosine = "unknown", None, None
        if candidates and candidates[0][1] >= AUTO_PROBABILITY:
            state = "ambiguous"
            winner = candidates[0][0]
            cosine = float((np.asarray(gallery[winner]) @ face.emb).max())
            if not elsewhere and cosine >= AUTO_COSINE:
                state, child = "auto", winner
                used.add(child)
        elif candidates and float((model.samples @ face.emb).max()) >= AMBIGUOUS_COSINE:
            state = "ambiguous"
        results[index] = {"face": face, "decision": state, "child_id": child,
                          "bands": audit.bands(candidates, cosine, AUTO_PROBABILITY, AUTO_COSINE),
                          "candidates": [{"child_id": key, "percent": round(value * 100)}
                                         for key, value in candidates[:TOP_K]] if state != "unknown" else []}
    return [results[index] for index in range(len(faces))]
