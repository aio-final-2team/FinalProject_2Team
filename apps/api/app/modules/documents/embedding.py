"""선택한 bge-m3 모델로 비어 있는 자료 조각·승인 질문의 벡터를 채운다."""

from app.core.pii_fields import pii_text

import os
from functools import lru_cache
from threading import Lock

from sqlalchemy import text

VERSION = "bge-m3@2-pii"
MODEL = "BAAI/bge-m3"
_MODEL_LOCK = Lock()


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
    if not enabled():
        return []
    try:
        vectors = _model().encode(texts, normalize_embeddings=True)
        return [[float(value) for value in vector] for vector in vectors]
    except Exception:  # noqa: BLE001 - 모델 내려받기·읽기 실패는 선택 기능만 끈다
        return []


def masker(connection, org_id):
    """벡터 입력만 원 범위의 아이·구성원·계정 이름과 연락처 형식을 가려요."""
    from app.core.field_crypto import decrypt
    from app.core.memory_rules import mask_child_names
    from agents.guardrails.sensitive import mask_sensitive
    names = []
    for table in ('children', 'users'):
        names.extend(decrypt(v, field=f'{table}.display_name') for v in connection.scalars(
            text(f'SELECT display_name FROM {table} WHERE org_id=:org'), {'org': org_id}))
    names.extend(decrypt(v, field='accounts.display_name') for v in connection.scalars(text("""
        SELECT a.display_name FROM accounts a WHERE EXISTS(
            SELECT 1 FROM users u WHERE u.account_id=a.id AND u.org_id=:org)
    """), {'org': org_id}))
    return lambda value: mask_sensitive(mask_child_names(value, names))


def masked(connection, org_id, value):
    return masker(connection, org_id)(value)


def fill_missing(connection, limit=None) -> int:
    """빈 문단·승인 질문 벡터만 채운다. 모델을 못 읽으면 자료는 그대로 둔다."""
    if not enabled():
        return 0
    filled, masks = 0, {}
    for table, content, vector_column in (('document_chunks', 'content', 'embedding'),
                                           ('saved_answers', 'question', 'question_embedding')):
        rows = connection.execute(pii_text(f"""
            SELECT id, org_id, {content} AS content FROM {table} WHERE {vector_column} IS NULL ORDER BY id LIMIT :limit
        """, reads=(f'content={table}.{content}',)), {"limit": limit - filled if limit is not None else 2147483647}).mappings().all()
        if not rows:
            continue
        for org in {row["org_id"] for row in rows}:
            if org not in masks:
                masks[org] = masker(connection, org)
        vectors = embed([masks[row["org_id"]](row["content"]) for row in rows])
        if len(vectors) != len(rows) or any(len(vector) != 1024 for vector in vectors):
            continue
        for row, vector in zip(rows, vectors):
            connection.execute(text(f"""
                UPDATE {table} SET {vector_column}=CAST(:vector AS vector), embedding_model=:model,
                    embedding_version=:version, pii_search_restore=NULL WHERE id=:id AND {vector_column} IS NULL
            """), {"id": row["id"], "vector": "[" + ",".join(map(str, vector)) + "]",
                   "model": MODEL, "version": VERSION})
        filled += len(rows)
    return filled
