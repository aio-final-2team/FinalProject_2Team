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


def _counting_model(monkeypatch):
    batches = []

    def encode(texts, normalize_embeddings):
        batches.append(list(texts))
        sleep(0.05)
        if "고장" in texts:
            raise RuntimeError("[TEST] encode failed")
        return [[float(len(text)), float(ord(text[0]))] for text in texts]

    monkeypatch.setattr(embedding, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "_recent", {})
    monkeypatch.setattr(embedding, "_model", lambda: SimpleNamespace(encode=encode))
    return batches


def _together(calls):
    start = Barrier(len(calls))

    def run(texts):
        start.wait(timeout=5)
        return embedding.embed(texts)

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(run, calls))


def test_searches_at_the_same_time_share_one_batch(monkeypatch):
    batches = _counting_model(monkeypatch)
    calls = [["가" * n, "나" * n] for n in range(1, 9)]
    assert _together(calls) == [[[n, float(ord("가"))], [n, float(ord("나"))]] for n in range(1, 9)]  # 각자 자기 글의 벡터만 받아요
    assert len(batches) <= 3 and sum(map(len, batches)) == 16


def test_failed_batch_is_empty_and_next_search_works(monkeypatch):
    _counting_model(monkeypatch)
    assert embedding.embed(["고장"]) == []
    assert embedding.embed(["가나"]) == [[2.0, float(ord("가"))]]


def test_large_document_does_not_hold_searches(monkeypatch):
    batches = _counting_model(monkeypatch)
    large = ["다"] * (embedding.BATCH + 1)
    with embedding._ENCODE_LOCK:  # 검색 묶음이 계산 중이어도 자료 조각은 따로 가요
        assert len(embedding.embed(large)) == len(large)
    assert batches == [large]


def test_searches_of_one_turn_are_read_together_and_reused(monkeypatch):
    from app.modules.documents.tools import RequestToolbox
    batches = _counting_model(monkeypatch)
    toolbox = RequestToolbox.__new__(RequestToolbox)
    toolbox.doc_types = ("notice", "menu")
    toolbox.prepare([{"tool": "documents", "args": {"doc_type": "notice", "query": " 재롱잔치 "}},
                     {"tool": "documents", "args": {"doc_type": "menu", "query": "양말"}},
                     {"tool": "documents", "args": {"doc_type": "없는 종류", "query": "빼요"}},
                     {"tool": "forecast", "args": {"date": "2026-12-23"}}])
    assert batches == [["재롱잔치", "양말"]]
    assert embedding.embed(["양말"]) == [[2.0, float(ord("양"))]] and len(batches) == 1  # 계산해 둔 것을 써요
    for n in range(0, embedding.RECENT, embedding.BATCH):
        embedding.embed([f"글 {n + k}" for k in range(embedding.BATCH)])
    assert len(embedding._recent) == embedding.RECENT and "양말" not in embedding._recent  # 메모리에 끝없이 쌓이지 않아요


def test_gather_prepares_before_calling_tools():
    from agents.graphs.gather import gather
    seen = []
    toolbox = SimpleNamespace(specs=lambda: [{"name": "documents"}], prepare=lambda calls: seen.append(("prepare", len(calls))),
                              call=lambda name, args: seen.append((name, args["query"])) or [])
    answer = {"calls": [{"tool": "documents", "args": {"query": q}} for q in ("가", "나")], "done": True}
    gather("[TEST] 질문", toolbox, SimpleNamespace(json=lambda prompt, payload: answer))
    assert seen == [("prepare", 2), ("documents", "가"), ("documents", "나")]
