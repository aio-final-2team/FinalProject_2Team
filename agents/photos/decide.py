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
        candidates = sorted(((key, value) for key, value in probabilities.items() if key in eligible),
                            key=lambda item: -item[1])
        audit.compare(probabilities, candidates)
        ranked.append((index, face, candidates))
    ranked.sort(key=lambda row: -row[2][0][1] if row[2] else 0)
    used, results = set(), {}
    for index, face, candidates in ranked:
        candidates = [(key, value) for key, value in candidates if key not in used]
        state, child, cosine = "unknown", None, None
        if candidates and candidates[0][1] >= AUTO_PROBABILITY:
            state = "ambiguous"
            winner = candidates[0][0]
            cosine = float((np.asarray(gallery[winner]) @ face.emb).max())
            if cosine >= AUTO_COSINE:
                state, child = "auto", winner
                used.add(child)
        elif candidates and float((model.samples @ face.emb).max()) >= AMBIGUOUS_COSINE:
            state = "ambiguous"
        results[index] = {"face": face, "decision": state, "child_id": child,
                          "bands": audit.bands(candidates, cosine, AUTO_PROBABILITY, AUTO_COSINE),
                          "candidates": [{"child_id": key, "percent": round(value * 100)}
                                         for key, value in candidates[:TOP_K]] if state != "unknown" else []}
    return [results[index] for index in range(len(faces))]
