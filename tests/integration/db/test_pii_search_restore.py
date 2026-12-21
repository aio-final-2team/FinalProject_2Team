"""검색 이전 복원 자료와 호출 내 원별 명부 재사용을 확인해요."""

from collections import Counter
import json

from alembic import command
import pytest
from sqlalchemy import event, text

from app.core.field_crypto import decrypt
from app.core.pii_fields import FIELDS
from app.mock import seed
from app.modules.documents import embedding
from db.seeds.documents import seed_documents
from db.seeds.memories import seed_memories
from db.seeds.pii import seed_text


@pytest.fixture(autouse=True)
def vectors(monkeypatch):
    seen = []
    monkeypatch.setattr(embedding, 'enabled', lambda: True)
    monkeypatch.setattr(embedding, 'embed', lambda values: seen.extend(values) or [[1.0]+[0.0]*1023 for _ in values])
    return seen


def test_mixed_vectors_and_metadata_restore_exactly(seeded_db, alembic_config, vectors):
    with seeded_db.begin() as conn:
        seed_documents(conn)
        seed_memories(conn)
    command.downgrade(alembic_config, '0055')
    tables = (('document_chunks', 'embedding'), ('saved_answers', 'question_embedding'))
    before = {}
    with seeded_db.begin() as conn:
        for table, column in tables:
            ids = list(conn.scalars(text(f'SELECT id FROM {table} ORDER BY id')))
            assert len(ids) >= 4
            for i, row_id in enumerate(ids):
                conn.execute(text(f'UPDATE {table} SET {column}=CAST(:vector AS vector), embedding_model=:model, embedding_version=:version WHERE id=:id'),
                             dict(id=row_id, vector=None if table == 'document_chunks' and i % 2 else str([0.5]+[0.0]*1023),
                                  model=None if table == 'document_chunks' and i % 3 == 0 else f'[TEST] model-{i % 2}',
                                  version=None if i % 3 == 1 else f'[TEST] version-{i % 3}'))
            before[table] = list(conn.execute(text(f'SELECT id,{column},embedding_model,embedding_version FROM {table} ORDER BY id')))
    command.upgrade(alembic_config, 'head')
    with seeded_db.connect() as conn:
        for table, column in tables:
            field = f'{table}.pii_search_restore'
            assert field in {spec.name for spec in FIELDS}
            rows = list(conn.execute(text(f'SELECT pii_search_restore,{column} FROM {table} ORDER BY id')))
            for row, old in zip(rows, before[table], strict=True):
                assert row[0].startswith('enc:v1:') and '[TEST]' not in row[0]
                assert json.loads(decrypt(row[0], field=field)) == dict(vector=old[1], model=old[2], version=old[3])
                assert row[1] is not None
    vectors.clear()
    command.downgrade(alembic_config, '0055')
    assert vectors == []  # 원래 행은 모델 호출 없이 저장한 벡터를 그대로 복원해요.
    with seeded_db.connect() as conn:
        for table, column in tables:
            assert list(conn.execute(text(f'SELECT id,{column},embedding_model,embedding_version FROM {table} ORDER BY id'))) == before[table]
            assert not conn.scalar(text("SELECT count(*) FROM information_schema.columns WHERE table_name=:table AND column_name='pii_search_restore'"), {'table': table})
    command.upgrade(alembic_config, 'head')


def test_rosters_loaded_once_per_org_across_batches_and_fresh_per_fill(seeded_db, alembic_config, vectors):
    with seeded_db.begin() as conn:
        seed_documents(conn)
    command.downgrade(alembic_config, '0055')
    with seeded_db.begin() as conn:
        seed_memories(conn)  # 질문도 문단과 같은 원별 가림 함수를 재사용해요.
        doc = conn.scalar(text('SELECT id FROM documents LIMIT 1'))
        conn.execute(text("INSERT INTO document_chunks(org_id,document_id,chunk_index,content) SELECT :org,:doc,1000+i,'[TEST] 가상원문' FROM generate_series(1,105) i"),
                     dict(org=seed.ORG, doc=doc))
        neighbor_doc = conn.scalar(seed_text(conn, "INSERT INTO documents(org_id,title,doc_type,source,content_sha256) VALUES (:org,:title,'notice','virtual','[TEST] neighbor') RETURNING id", writes={'title': 'documents.title'}), dict(org=seed.NEIGHBORHOOD_ORG, title='[TEST] 이웃문서'))
        conn.execute(text("INSERT INTO document_chunks(org_id,document_id,chunk_index,content) SELECT :org,:doc,2000+i,'[TEST] 이웃원문' FROM generate_series(1,3) i"),
                     dict(org=seed.NEIGHBORHOOD_ORG, doc=neighbor_doc))
        orgs = set(conn.scalars(text('SELECT org_id FROM document_chunks UNION SELECT org_id FROM saved_answers')))
    calls = Counter()
    def count(conn, cursor, statement, parameters, context, executemany):
        for table in ('children', 'users', 'accounts'):
            if f'SELECT display_name FROM {table} WHERE org_id=' in statement or (table == 'accounts' and 'SELECT a.display_name FROM accounts a WHERE EXISTS' in statement):
                calls[table] += 1
    event.listen(seeded_db, 'before_cursor_execute', count)
    try:
        command.upgrade(alembic_config, 'head')
        assert calls == dict.fromkeys(('children', 'users', 'accounts'), len(orgs))
        for attempt in range(2):
            calls.clear()
            with seeded_db.begin() as conn:
                name = '[TEST] 새명부' + str(attempt)
                conn.execute(seed_text(conn, 'UPDATE children SET display_name=:name WHERE id=:id', writes={'name': 'children.display_name'}), dict(name=name, id=seed.CHILD))
                conn.execute(seed_text(conn, 'UPDATE document_chunks SET embedding=NULL,content=:content', writes={'content': 'document_chunks.content'}), dict(content=name+' 식단 010-0000-4321'))
                vectors.clear()
                count_rows = conn.scalar(text('SELECT count(*) FROM document_chunks'))
                assert embedding.fill_missing(conn) == count_rows
                assert all('010-0000-4321' not in value for value in vectors)
                neighbor_count = conn.scalar(text('SELECT count(*) FROM document_chunks WHERE org_id=:org'), {'org': seed.NEIGHBORHOOD_ORG})
                assert sum(name in value for value in vectors) == neighbor_count
                assert calls == dict.fromkeys(('children', 'users', 'accounts'), len(orgs))
    finally:
        event.remove(seeded_db, 'before_cursor_execute', count)
