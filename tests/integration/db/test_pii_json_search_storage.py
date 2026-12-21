"""E2b 사전검사·검색 복원 무효화·파이썬 비교의 PG 동등성을 확인해요."""
import json
from datetime import date

from alembic import command
import pytest
from sqlalchemy import event, text

from app.core.pii_fields import patch_json
from app.maintenance.after_restore import _jsonb_equal
from app.mock import seed
from app.modules.documents import embedding
from db.seeds.history import menu_line
from tests.integration.db.test_pii_search import migration

pytestmark = pytest.mark.usefixtures('pii_migration_vectors')


def test_python_json_matches_postgres(seeded_db):
    samples = [None, True, False, 0, 1, 1.0, '', [], {}, [True], [1],
               {'b': [1, {'x': True}], 'a': 1}, {'a': 1.0, 'b': [1.0, {'x': True}]}]
    with seeded_db.connect() as conn:
        for left in samples:
            for right in samples:
                expected = conn.scalar(text('SELECT CAST(:a AS jsonb)=CAST(:b AS jsonb)'),
                                       dict(a=json.dumps(left), b=json.dumps(right)))
                assert _jsonb_equal(left, right) == expected


@pytest.mark.parametrize('mode', ['bad', 'empty', 'nan'])
def test_preflight_fails_even_on_empty_tables(db_engine, alembic_config, monkeypatch, mode):
    command.upgrade(alembic_config, 'head')
    with db_engine.begin() as conn:
        conn.execute(text('TRUNCATE organizations CASCADE'))
    command.downgrade(alembic_config, '0055')
    with monkeypatch.context() as patch:
        patch.setattr(embedding, 'enabled', lambda: True)
        patch.setattr(embedding, 'embed', lambda values: {'bad': [[1.0]], 'empty': [], 'nan': [[float('nan')]*1024]}.get(mode, []))
        with pytest.raises(RuntimeError, match='0056 검색'):
            command.upgrade(alembic_config, 'head')
    with db_engine.connect() as conn:
        assert conn.scalar(text('SELECT version_num FROM alembic_version')) == '0055'
        assert not conn.scalar(text("SELECT count(*) FROM information_schema.columns WHERE column_name='pii_search_restore'"))
    command.upgrade(alembic_config, 'head')


def test_refill_invalidates_restore_and_downgrade_keeps_current_vectors(seeded_db, alembic_config):
    command.downgrade(alembic_config, '0055')
    command.upgrade(alembic_config, 'head')
    with seeded_db.begin() as conn:
        ids = list(conn.scalars(text('SELECT id FROM document_chunks ORDER BY id LIMIT 2')))
        conn.execute(text('UPDATE document_chunks SET embedding=NULL WHERE id=:id'), {'id': ids[0]})
        assert embedding.fill_missing(conn) >= 1
        assert conn.scalar(text('SELECT pii_search_restore FROM document_chunks WHERE id=:id'), {'id': ids[0]}) is None
        # 새로 넣고 아직 추론하지 않은 행도 모델·판 NULL을 그대로 유지해요.
        conn.execute(text('UPDATE document_chunks SET embedding=NULL,embedding_model=NULL,embedding_version=NULL,pii_search_restore=NULL WHERE id=:id'), {'id': ids[1]})
        before = list(conn.execute(text('SELECT id,embedding,embedding_model,embedding_version FROM document_chunks WHERE id=ANY(:ids) ORDER BY id'), {'ids': ids}))
    command.downgrade(alembic_config, '0055')
    with seeded_db.connect() as conn:
        assert list(conn.execute(text('SELECT id,embedding,embedding_model,embedding_version FROM document_chunks WHERE id=ANY(:ids) ORDER BY id'), {'ids': ids})) == before
    command.upgrade(alembic_config, 'head')


def test_batch_environment_and_encrypted_checks(seeded_db, alembic_config, monkeypatch):
    command.downgrade(alembic_config, '0055')
    monkeypatch.setenv('PII_SEARCH_BATCH_SIZE', '2')
    queries = []
    def observe(conn, cursor, statement, params, context, many):
        if 'FOR UPDATE' in statement and 'document_chunks' in statement:
            queries.append(params['batch'])
    event.listen(seeded_db, 'before_cursor_execute', observe)
    try:
        command.upgrade(alembic_config, 'head')
    finally:
        event.remove(seeded_db, 'before_cursor_execute', observe)
    assert queries and set(queries) == {2}
    with seeded_db.connect() as conn:
        for table, column in [*migration().FIELDS, ('events', 'secure_detail'), ('event_checks', 'event_key'), ('document_chunks', 'pii_search_restore'), ('saved_answers', 'pii_search_restore')]:
            assert conn.scalar(text('SELECT count(*) FROM pg_constraint WHERE conname=:name'), {'name': f'{table}_{column}_pii_check'}) == 1


def test_menu_and_patch_do_not_retransmit_plaintext(seeded_db):
    from app.modules.daily_notes.runner import _legacy_materials
    day = date(2026, 12, 21)
    statements = []
    def observe(conn, cursor, statement, params, context, many):
        statements.append(statement)
    event.listen(seeded_db, 'before_cursor_execute', observe)
    try:
        with seeded_db.begin() as conn:
            menu_line(conn, day)
            _legacy_materials(conn, {'note_date': day}, {'org': seed.ORG, 'class': seed.CLASS_STAR, 'date': day})
            patch_json(conn, 'requests.care_detail', 'id IN (SELECT id FROM requests ORDER BY id LIMIT 1)', {}, {'pickup_name': '[TEST] 가상인계자'})
    finally:
        event.remove(seeded_db, 'before_cursor_execute', observe)
    assert not any('unnest(' in sql or 'SELECT :content' in sql for sql in statements)


def test_menu_predicates_match_pg_for_synthetic_samples(seeded_db):
    import re
    # 제품 원문 대신 합성 표본만 DB로 보내 이전 PG 연산과 대조해요.
    values = ['|12-21(식단)', '| 12-21(식단)', '|\t12-21(식단)', '|\n12-21(식단)',
              '12-21(식단)', '| 12-210(식단)', '| 12-21', '| 12-21 ', '|12-21x',
              '| 12-20(식단)', '|12-21가', '앞|12-21(식단)', '|12-21\n', '|12-21０',
              '|\r12-21(', '|\v12-21(', '|\f12-21(', '|12-21[', '', '|12-210',
              '|12-21\t', '|12-21🙂']
    with seeded_db.connect() as conn:
        for pattern in [r'\|\s*12-21([^0-9]|$)', r'\|\s*12-21\(']:
            for value in values:
                expected = conn.scalar(text('SELECT :value ~ :pattern'), dict(value=value, pattern=pattern))
                assert bool(re.search(pattern, value)) == expected


def test_uuid_and_private_qa_traces_keep_response(seeded_db, monkeypatch):
    from dataclasses import replace
    from uuid import uuid4
    from app.api.routes import qa_sandbox
    from app.core.pii_fields import event_write
    from types import SimpleNamespace
    trace_ids = [str(uuid4()), '[TEST] private trace']
    with seeded_db.begin() as conn:
        for trace in trace_ids:
            event_write(conn, "INSERT INTO events(org_id,actor_type,action,detail,secure_detail) VALUES (:org,'system','checked',CAST(:detail AS jsonb),:secure_detail)",
                        {'org': seed.ORG, 'detail': {'trace_id': trace}})
    monkeypatch.setattr(qa_sandbox, 'settings', replace(qa_sandbox.settings, data_backend='db'))
    monkeypatch.setattr(qa_sandbox, 'transaction', seeded_db.begin)
    for trace in trace_ids:
        result = qa_sandbox.traces(trace, SimpleNamespace(org_id=seed.ORG))
        assert len(result['events']) == 1 and result['events'][0]['detail']['trace_id'] == trace


def test_later_embedding_batch_failure_rolls_back_all_rows(seeded_db, alembic_config, monkeypatch):
    command.downgrade(alembic_config, '0055')
    with seeded_db.connect() as conn:
        before = list(conn.execute(text('SELECT * FROM document_chunks ORDER BY id')))
    assert len(before) > 1
    calls = []
    def infer(values):
        calls.append(values)
        return [] if len(calls) == 3 else [[1.0]+[0.0]*1023 for _ in values]
    with monkeypatch.context() as patch:
        patch.setenv('PII_SEARCH_BATCH_SIZE', '1')
        patch.setattr(embedding, 'embed', infer)
        with pytest.raises(RuntimeError, match='검색 벡터'):
            command.upgrade(alembic_config, 'head')
    assert len(calls) == 3  # 사전검사·첫 배치 성공 뒤 다음 배치만 실패해요.
    with seeded_db.connect() as conn:
        assert conn.scalar(text('SELECT version_num FROM alembic_version')) == '0055'
        assert list(conn.execute(text('SELECT * FROM document_chunks ORDER BY id'))) == before
        assert not conn.scalar(text("SELECT count(*) FROM information_schema.columns WHERE column_name='pii_search_restore'"))
    command.upgrade(alembic_config, 'head')


@pytest.mark.parametrize('refill', [False, True])
def test_disabled_model_seals_vectors_and_restores_or_refills(seeded_db, alembic_config, monkeypatch, refill):
    from app.core.field_crypto import decrypt
    from db.seeds.documents import seed_documents
    from db.seeds.memories import seed_memories
    with seeded_db.begin() as conn:
        seed_documents(conn)
        seed_memories(conn)
    command.downgrade(alembic_config, '0055')
    tables = (('document_chunks', 'embedding'), ('saved_answers', 'question_embedding'))
    before = {}
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE document_chunks SET embedding=NULL,embedding_model=NULL,embedding_version='[TEST] no vector' WHERE id=(SELECT min(id) FROM document_chunks)"))
        conn.execute(text("UPDATE document_chunks SET content='[TEST] 010-0000-4321'"))
        conn.execute(text("UPDATE saved_answers SET question='[TEST] 010-0000-4321'"))
        for table, vector in tables:
            before[table] = list(conn.execute(text(f'SELECT id,{vector},embedding_model,embedding_version FROM {table} ORDER BY id')))
            assert before[table]
    with monkeypatch.context() as patch:
        patch.setattr(embedding, 'enabled', lambda: False)
        patch.setattr(embedding, 'embed', lambda values: pytest.fail('disabled model must not infer'))
        command.upgrade(alembic_config, 'head')
        with seeded_db.begin() as conn:
            for table, vector in tables:
                rows = list(conn.execute(text(f'SELECT id,{vector},embedding_model,embedding_version,pii_search_restore FROM {table} ORDER BY id')))
                for row, old in zip(rows, before[table], strict=True):
                    if old[1] is None:
                        assert tuple(row[1:4]) == tuple(old[1:4])
                        assert row[4] is None
                    else:
                        assert tuple(row[1:4]) == (None, None, None)
                        assert row[4].startswith('enc:v1:')
                        assert json.loads(decrypt(row[4], field=f'{table}.pii_search_restore')) == dict(vector=old[1], model=old[2], version=old[3])
                for t, column in migration().FIELDS:
                    if t == table:
                        assert conn.scalar(text(f"SELECT count(*) FROM {table} WHERE {column} !~ '^enc:v1:[^:]+:.+$'")) == 0
            assert embedding.fill_missing(conn) == 0
    if refill:
        seen = []
        monkeypatch.setattr(embedding, 'embed', lambda values: seen.extend(values) or [[0.5]+[0.0]*1023 for _ in values])
        with seeded_db.begin() as conn:
            assert embedding.fill_missing(conn, limit=1) == 1
            expected = sum(len(rows) for rows in before.values())
            assert embedding.fill_missing(conn) == expected - 1
            assert len(seen) == expected
            assert all('010-0000-4321' not in value for value in seen)
            for table, vector in tables:
                assert conn.scalar(text(f'SELECT count(*) FROM {table} WHERE pii_search_restore IS NOT NULL')) == 0
                before[table] = list(conn.execute(text(f'SELECT id,{vector},embedding_model,embedding_version FROM {table} ORDER BY id')))
                assert all(row[1] is not None and row[2:] == (embedding.MODEL, embedding.VERSION) for row in before[table])
    command.downgrade(alembic_config, '0055')
    with seeded_db.connect() as conn:
        for table, vector in tables:
            assert list(conn.execute(text(f'SELECT id,{vector},embedding_model,embedding_version FROM {table} ORDER BY id'))) == before[table]
        assert conn.scalar(text("SELECT is_nullable FROM information_schema.columns WHERE table_name='saved_answers' AND column_name='question_embedding'")) == 'NO'
    command.upgrade(alembic_config, 'head')


def test_disabled_model_upgrades_empty_tables(db_engine, alembic_config, monkeypatch):
    command.upgrade(alembic_config, 'head')
    with db_engine.begin() as conn:
        conn.execute(text('TRUNCATE organizations CASCADE'))
    command.downgrade(alembic_config, '0055')
    monkeypatch.setattr(embedding, 'enabled', lambda: False)
    monkeypatch.setattr(embedding, 'embed', lambda values: pytest.fail('disabled model must not infer'))
    command.upgrade(alembic_config, 'head')
    with db_engine.connect() as conn:
        assert conn.scalar(text('SELECT version_num FROM alembic_version')) == '0056'
