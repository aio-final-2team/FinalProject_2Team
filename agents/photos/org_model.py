"""원별 얼굴 모음이 달라질 때만 소프트맥스 분류기를 다시 배워요."""

from dataclasses import dataclass
from hashlib import sha256
from threading import Timer

import numpy as np

_cache = {}
KEEP_SECONDS = 600


def forget(org_id):
    _cache.pop(org_id, None)


def _expire(org_id, digest):
    if (cached := _cache.get(org_id)) and cached[0] == digest:
        forget(org_id)


@dataclass
class OrgModel:
    children: tuple
    samples: np.ndarray
    weights: np.ndarray
    bias: np.ndarray

    def probabilities(self, embedding):
        if not self.children:
            return {}
        scores = self.weights @ embedding + self.bias
        values = np.exp(scores - scores.max())
        return dict(zip(self.children, (values / values.sum()).tolist()))


def get_model(org_id, gallery):
    """gallery는 이 원의 {아이 ID: [정규화한 특징값, …]}만 받아요."""
    children = tuple(sorted((key for key, rows in gallery.items() if len(rows)), key=str))
    arrays = [np.asarray(gallery[key], dtype=float) for key in children]
    signature = sha256()
    for child, array in zip(children, arrays):
        signature.update(str((child, array.shape)).encode())
        signature.update(array.tobytes())
    digest = signature.digest()
    cached = _cache.get(org_id)
    if cached is not None and cached[0] == digest:
        return cached[1]
    samples = np.concatenate(arrays) if arrays else np.empty((0, 512))
    weights, bias = np.zeros((len(children), samples.shape[1])), np.zeros(len(children))
    if children:
        labels = np.repeat(np.arange(len(children)), [len(array) for array in arrays])
        for _ in range(2000):
            scores = samples @ weights.T + bias
            values = np.exp(scores - scores.max(axis=1, keepdims=True))
            values /= values.sum(axis=1, keepdims=True)
            values[np.arange(len(labels)), labels] -= 1
            weights -= 2.0 * (values.T @ samples / len(labels) + 1e-4 * weights)
            bias -= 2.0 * values.mean(axis=0)
    model = OrgModel(children, samples, weights, bias)
    # 이전 판을 남기지 않아 삭제한 얼굴이 캐시에 계속 쌓이지 않아요.
    _cache[org_id] = digest, model
    # 퇴소·동의 철회 때 forget은 그 일을 한 프로세스만 지워요. 다른 서버와 일꾼은 배운 지 10분이 지나면 스스로 버려요.
    timer = Timer(KEEP_SECONDS, _expire, (org_id, digest))
    timer.daemon = True
    timer.start()
    return model
