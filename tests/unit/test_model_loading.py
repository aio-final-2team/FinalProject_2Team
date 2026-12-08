"""[TEST] 무거운 모델은 동시 첫 호출에도 한 번만 준비해요."""

from concurrent.futures import ThreadPoolExecutor
import sys
from threading import Barrier
from time import sleep
from types import SimpleNamespace

import pytest

from agents.photos import faces
from app.modules.documents import embedding


@pytest.fixture(params=["embedding", "faces"])
def loader(request, monkeypatch, tmp_path):
    module = embedding if request.param == "embedding" else faces
    cache = module._load_model
    cache.cache_clear()
    calls = []
    prepared = []

    class FakeModel:
        def __init__(self, *args, **kwargs):
            calls.append(self)
            sleep(0.05)

        def prepare(self, **kwargs):
            prepared.append(self)

    if module is embedding:
        monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=FakeModel))
        load = module._model
    else:
        folder = tmp_path / "models/buffalo_l"
        folder.mkdir(parents=True)
        for name in ("det_10g.onnx", "w600k_r50.onnx"):
            (folder / name).touch()
        monkeypatch.setitem(sys.modules, "insightface.app", SimpleNamespace(FaceAnalysis=FakeModel))

        def load():
            return module._model(str(tmp_path))

    try:
        yield SimpleNamespace(load=load, calls=calls, prepared=prepared, model=FakeModel, module=module)
    finally:
        cache.cache_clear()


def test_concurrent_first_calls_share_one_ready_model(loader):
    start = Barrier(8)

    def load(_):
        start.wait(timeout=5)
        return loader.load()

    with ThreadPoolExecutor(max_workers=8) as pool:
        models = list(pool.map(load, range(8)))

    assert len(loader.calls) == 1
    assert all(model is models[0] for model in models)
    assert loader.load() is models[0]
    if loader.module is faces:
        assert loader.prepared == [models[0]]


def test_failed_model_load_can_retry(loader, monkeypatch):
    original_init = loader.model.__init__

    def fail(self, *args, **kwargs):
        raise RuntimeError("[TEST] model unavailable")

    monkeypatch.setattr(loader.model, "__init__", fail)
    with pytest.raises(RuntimeError, match="model unavailable"):
        loader.load()
    monkeypatch.setattr(loader.model, "__init__", original_init)
    assert loader.load() is loader.load()
    assert len(loader.calls) == 1
