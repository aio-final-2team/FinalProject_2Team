"""선택한 bge-m3 모델로 비어 있는 자료 조각의 벡터를 채운다."""

import logging
import os
from functools import lru_cache
from threading import Lock

from sqlalchemy import text

VERSION = "bge-m3@1"
MODEL = "BAAI/bge-m3"
log = logging.getLogger(__name__)
_MODEL_LOCK = Lock()
BATCH = 16  # 이보다 많은 글(자료 올릴 때의 조각들)은 따로 계산해서 문의 검색이 뒤에서 기다리지 않게 해요
RECENT = 256  # 최근에 바꾼 글의 벡터를 이만큼 메모리에 둬요. 벡터는 글만으로 정해져서 다시 써도 같아요
_waiting, _recent, _WAITING_LOCK, _ENCODE_LOCK = [], {}, Lock(), Lock()


@lru_cache(maxsize=1)
def _load_model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODEL)


def _model():
    with _MODEL_LOCK:
        return _load_model()


def enabled() -> bool:
    if os.getenv("EMBEDDING_MODEL", "") != MODEL:
        return False
    try:
        import sentence_transformers  # noqa: F401
    except ImportError:
        return False
    return True


def embed(texts: list[str]) -> list[list[float]]:
    """문의 여러 건이 동시에 검색하면 각자 계산하며 코어를 다투지 않고, 앞 계산이 도는 동안 모인 것을 한 번에 계산해요.
    곧 검색할 글들을 한꺼번에 넘겨 두면, 하나씩 검색할 때는 계산해 둔 벡터를 써요."""
    if not enabled():
        return []
    if len(texts) > BATCH:
        return _encode(texts)
    with _WAITING_LOCK:
        found = {value: _recent[value] for value in texts if value in _recent}
    missing = [value for value in dict.fromkeys(texts) if value not in found]
    if missing:
        vectors = _together(missing)
        if len(vectors) != len(missing):
            return []
        found |= zip(missing, vectors)
        with _WAITING_LOCK:
            _recent.update(zip(missing, vectors))
            while len(_recent) > RECENT:
                _recent.pop(next(iter(_recent)))
    return [found[value] for value in texts]


def _together(texts):
    job = {"texts": texts}
    with _WAITING_LOCK:
        _waiting.append(job)
    with _ENCODE_LOCK:
        if "vectors" not in job:  # 앞 사람이 내 것까지 계산해 줬으면 바로 돌아가요
            with _WAITING_LOCK:
                jobs = _waiting[:]
                _waiting.clear()
            vectors = _encode([value for each in jobs for value in each["texts"]])
            for each in jobs:
                each["vectors"], vectors = vectors[:len(each["texts"])], vectors[len(each["texts"]):]
    return job["vectors"]


def _encode(texts):
    try:
        vectors = _model().encode(texts, normalize_embeddings=True)
        return [[float(value) for value in vector] for vector in vectors]
    except Exception:  # noqa: BLE001 - 모델 내려받기·읽기 실패는 선택 기능만 끈다
        return []


def fill_missing(connection, limit=None, document_id=None) -> int:
    """빈 조각만 채운다. 문서를 정하면 그 문서만. 모델을 못 읽으면 자료는 그대로 둔다."""
    if not enabled():
        return 0
    rows = connection.execute(text("""
        SELECT id, content FROM document_chunks WHERE embedding IS NULL
          AND (CAST(:document AS uuid) IS NULL OR document_id = CAST(:document AS uuid)) ORDER BY id LIMIT :limit
    """), {"limit": limit if limit is not None else 2147483647,
           "document": str(document_id) if document_id else None}).mappings().all()
    if not rows:
        return 0
    vectors = embed([row["content"] for row in rows])
    if len(vectors) != len(rows) or any(len(vector) != 1024 for vector in vectors):
        return 0
    for row, vector in zip(rows, vectors):
        connection.execute(text("""
            UPDATE document_chunks SET embedding=CAST(:vector AS vector), embedding_model=:model,
                embedding_version=:version WHERE id=:id AND embedding IS NULL
        """), {"id": row["id"], "vector": "[" + ",".join(map(str, vector)) + "]",
               "model": MODEL, "version": VERSION})
    return len(rows)


def index_document(document_id) -> None:
    """방금 올린 자료를 바로 뜻으로 찾을 수 있게 해요. 실패해도 등록은 그대로 두고, 5분 점검이 다시 채워요."""
    from app.core.db import transaction  # DB 없이 도는 대역 모드에서도 이 파일을 읽어요
    try:
        with transaction() as connection:
            fill_missing(connection, document_id=document_id)
    except Exception as error:  # noqa: BLE001 - 벡터가 없어도 낱말로는 찾아요
        log.warning("자료 벡터 채우기 실패 %s: %s", document_id, type(error).__name__)


def sweep_missing() -> int:
    """못 채운 조각을 조금씩 채워요. 한 번에 몰아서 계산하면 문의 검색이 기다려요."""
    from app.core.db import transaction
    with transaction() as connection:
        return fill_missing(connection, limit=BATCH)
