"""검색 저장·가림·0056의 원자적 왕복을 가짜 임베딩으로 검증해요."""

import importlib.util
from pathlib import Path

from alembic import command
import pytest
from sqlalchemy import text

from app.core.field_crypto import decrypt, encrypt, reset_keyring
from app.mock import seed
from app.modules.documents import embedding, search
from db.seeds.pii import seed_text


@pytest.fixture(autouse=True)
def fake_vectors(monkeypatch):
    calls = []
    def embed(values):
        calls.extend(values)
        return [[1.0, float('식단' in v)] + [0.0] * 1022 for v in values]
    monkeypatch.setattr(embedding, 'enabled', lambda: True)
    monkeypatch.setattr(embedding, 'embed', embed)
    return calls


def migration():
    path = Path(__file__).resolve().parents[3]/'apps/api/migrations/versions/0056_pii_search.py'
    spec = importlib.util.spec_from_file_location('search_migration', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_masked_fill_and_query_keep_original_search_response(seeded_db, fake_vectors):
    with seeded_db.begin() as conn:
        name = conn.scalar(text('SELECT display_name FROM children WHERE id=:id'), {'id': seed.CHILD})
        name = decrypt(name, field='children.display_name')
        original = f'{name} 식단 010-0000-4321'
        conn.execute(seed_text(conn, 'UPDATE document_chunks SET content=:content,embedding=NULL',
                               writes={'content': 'document_chunks.content'}), {'content': original})
        assert embedding.fill_missing(conn) > 0
        assert all(name not in v and '010-0000-4321' not in v for v in fake_vectors)
        assert migration().masked(conn, seed.ORG, original) == embedding.masked(conn, seed.ORG, original)
        vec = search.query_vector(original, connection=conn, org_id=seed.ORG)
        rows = search.active_chunks(conn, seed.ORG, ['menu', 'notice', 'schedule'], None, search.datetime.now(search.KST).date(), vector=vec)
        assert rows and all(r['content'] == original for r in rows)
        assert search.rank(rows, '식단', search.datetime.now(search.KST).date(), 5)
        assert name not in fake_vectors[-1] and '010-0000-4321' not in fake_vectors[-1]
        assert all(r.content.startswith('enc:v1:') for r in conn.execute(text('SELECT content FROM document_chunks')))


def test_0056_rebuilds_every_vector_and_restores_original_text(seeded_db, alembic_config, fake_vectors):
    command.downgrade(alembic_config, '0055')
    with seeded_db.begin() as conn:
        doc = conn.scalar(text('SELECT id FROM documents LIMIT 1'))
        conn.execute(text("INSERT INTO document_chunks(org_id,document_id,chunk_index,content) SELECT :org,:doc,1000+i,:content FROM generate_series(1,105) i"),
                     dict(org=seed.ORG, doc=doc, content='[TEST] 표지 식단 010-0000-4321'))
        before = list(conn.execute(text('SELECT id,content FROM document_chunks ORDER BY id')))
    fake_vectors.clear()
    command.upgrade(alembic_config, 'head')
    assert fake_vectors[0] == '0056 model readiness'
    assert len(fake_vectors) == len(before) + 1
    assert all('010-0000-4321' not in v for v in fake_vectors)
    with seeded_db.connect() as conn:
        restored = [(r.id, decrypt(r.content, field='document_chunks.content')) for r in conn.execute(text('SELECT id,content FROM document_chunks ORDER BY id'))]
        assert restored == [tuple(r) for r in before]
        assert conn.scalar(text("SELECT count(*) FROM document_chunks WHERE embedding IS NULL OR embedding_version<>'bge-m3@2-pii'")) == 0
    command.downgrade(alembic_config, '0055')
    with seeded_db.connect() as conn:
        assert list(conn.execute(text('SELECT id,content FROM document_chunks ORDER BY id'))) == before
        assert conn.scalar(text("SELECT count(*) FROM document_chunks WHERE embedding_version<>'bge-m3@1'")) == 0
    command.upgrade(alembic_config, 'head')


@pytest.mark.parametrize('bad', [[], [[1.0]], [[float('nan')]*1024]])
def test_0056_bad_vectors_roll_back_all_rows(seeded_db, alembic_config, monkeypatch, bad):
    command.downgrade(alembic_config, '0055')
    with seeded_db.connect() as conn:
        before = list(conn.execute(text('SELECT * FROM document_chunks ORDER BY id')))
    monkeypatch.setattr(embedding, 'embed', lambda values: bad)
    with pytest.raises(RuntimeError, match='검색 벡터'):
        command.upgrade(alembic_config, 'head')
    with seeded_db.connect() as conn:
        assert conn.scalar(text('SELECT version_num FROM alembic_version')) == '0055'
        assert list(conn.execute(text('SELECT * FROM document_chunks ORDER BY id'))) == before


@pytest.mark.parametrize('direction', ['upgrade', 'downgrade'])
def test_0056_requires_keys_on_empty_database(db_engine, alembic_config, monkeypatch, direction):
    # 이전 사례가 남긴 데이터도 가짜 모델로 먼저 정상 변환해요.
    command.upgrade(alembic_config, 'head')
    with db_engine.begin() as conn:
        conn.execute(text('TRUNCATE organizations CASCADE'))
    if direction == 'upgrade':
        command.downgrade(alembic_config, '0055')
    try:
        with monkeypatch.context() as patch:
            for key in ('PII_KEYS', 'PII_ACTIVE_KEY', 'PII_INDEX_KEY'):
                patch.delenv(key, raising=False)
            reset_keyring()
            with pytest.raises(RuntimeError, match='PII_KEYS'):
                getattr(command, direction)(alembic_config, 'head' if direction == 'upgrade' else '0055')
    finally:
        reset_keyring()
    command.upgrade(alembic_config, 'head')


def test_saved_answer_fields_use_distinct_aad(seeded_db):
    from app.core.pii_fields import codec_row
    value = {'question': '[TEST] 사적 질문', 'answer': '[TEST] 사적 답변'}
    sealed = codec_row(value, 'saved_answers')
    assert codec_row(sealed, 'saved_answers', decrypting=True) == value
    with pytest.raises(Exception):
        decrypt(encrypt(value['question'], field='saved_answers.question'), field='saved_answers.answer')


def test_saved_answers_migration_and_rank_round_trip(seeded_db, alembic_config, fake_vectors):
    from db.seeds.documents import seed_documents
    from db.seeds.memories import seed_memories
    with seeded_db.begin() as conn:
        seed_documents(conn)
        assert seed_memories(conn) == 30
    command.downgrade(alembic_config, '0055')
    query = """SELECT id,question,answer,status,source_card_id,approved_by FROM saved_answers ORDER BY id"""
    rank = """SELECT id FROM saved_answers ORDER BY question_embedding <=> CAST(:vector AS vector),id"""
    vector = '[1.0,'+','.join(['0.0']*1023)+']'
    with seeded_db.connect() as conn:
        before = list(conn.execute(text(query)))
        order = list(conn.scalars(text(rank), {'vector': vector}))
    command.upgrade(alembic_config, 'head')
    with seeded_db.connect() as conn:
        for row, old in zip(conn.execute(text(query)), before, strict=True):
            assert row.id == old.id
            assert decrypt(row.question, field='saved_answers.question') == old.question
            assert decrypt(row.answer, field='saved_answers.answer') == old.answer
            assert tuple(row)[3:] == tuple(old)[3:]
        assert list(conn.scalars(text(rank), {'vector': vector})) == order
    command.downgrade(alembic_config, '0055')
    with seeded_db.connect() as conn:
        assert list(conn.execute(text(query))) == before
        assert list(conn.scalars(text(rank), {'vector': vector})) == order
    command.upgrade(alembic_config, 'head')


def test_qa_template_reuses_vectors_by_decrypted_content_without_changing_public_rows(seeded_db):
    from db.seeds.documents import seed_documents
    from db.seeds.qa_orgs import template
    with seeded_db.begin() as conn:
        seed_documents(conn)
        assert embedding.fill_missing(conn) > 0
        before = list(conn.execute(text('SELECT * FROM document_chunks ORDER BY id')))
        rows = template(conn)['document_chunks']
        assert rows and all(row['content'].startswith('enc:v1:') for row in rows)
        assert all(row['embedding_version'] == embedding.VERSION for row in rows)
        assert list(conn.execute(text('SELECT * FROM document_chunks ORDER BY id'))) == before
