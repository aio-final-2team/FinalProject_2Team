"""본문 저장 보호·기존 응답·0053 왕복을 격리 PostgreSQL에서 확인해요."""

from collections import Counter
import importlib.util
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text

from app.core.field_crypto import decrypt, keyring, reset_keyring
from app.core.pii_fields import FIELDS, pii_text
from app.mock import seed

pytestmark = pytest.mark.usefixtures('pii_migration_vectors')

ROOT = Path(__file__).resolve().parents[3]


def migration():
    spec = importlib.util.spec_from_file_location('pii_texts_migration', ROOT / 'apps/api/migrations/versions/0053_pii_texts.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_seeded_texts_are_encrypted_and_readable(seeded_db):
    targets = migration().FIELDS
    assert len(targets) == 22
    assert set(targets) <= {(item.table, item.column) for item in FIELDS}
    with seeded_db.connect() as conn:
        nonempty = set()
        for table, column in targets:
            values = list(conn.scalars(text(f'SELECT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL')))
            for value in values:
                assert value.startswith('enc:v1:'), (table, column)
                decrypt(value, field=f'{table}.{column}')
            if values:
                nonempty.add(table)
        assert {'requests', 'request_messages', 'documents', 'feed_posts'} <= nonempty
        rows = conn.execute(pii_text('SELECT r.title,m.body FROM requests r JOIN request_messages m ON m.request_id=r.id',
                                    reads=('requests.title', 'request_messages.body'))).all()
        assert rows and all(not (value or '').startswith('enc:v1:') for row in rows for value in row)


def test_request_and_record_api_return_original_text(seeded_db):
    from app.api.schemas.daily_records import DailyRecordIn
    from app.api.schemas.requests import RequestCreateIn
    from app.core.users import get_user
    from app.modules.daily_records import records
    from app.modules.requests.commands import intake
    from app.modules.requests.ports import get_request, messages

    parent = get_user(seed.PARENT)
    payload = RequestCreateIn(client_request_id='pii-texts-api', type='inquiry', body='[TEST] 개인정보 표지\n두 번째 줄', child_id=seed.CHILD)
    with seeded_db.begin() as conn:
        result, _ = intake(conn, parent, **payload.model_dump(), trace_id=None, design='legacy')
    request_id = result['id']
    with seeded_db.connect() as conn:
        assert get_request(conn, seed.ORG, request_id)['body'] == payload.body
        assert messages(conn, seed.ORG, request_id)[0]['body'] == payload.body
        assert '[TEST] 개인정보 표지' not in conn.scalar(text('SELECT body FROM requests WHERE id=:id'), {'id': request_id})
    teacher = get_user(seed.TEACHER)
    saved = records.create(teacher, seed.CLASS_STAR,
                           DailyRecordIn(child_id=seed.CHILD, note_date='2026-12-17', body='[TEST] 관찰 원문'))
    assert saved['body'] == '[TEST] 관찰 원문'
    assert any(row['body'] == saved['body'] for row in records.list_records(teacher, seed.CLASS_STAR, saved['note_date'])['items'])


def test_migration_converts_existing_rows_and_restores_plaintext(db_engine, alembic_config):
    command.upgrade(alembic_config, 'head')
    command.downgrade(alembic_config, '0050')
    from db.seeds.demo import seed_demo
    with db_engine.begin() as conn:
        conn.execute(text('TRUNCATE organizations CASCADE'))
        seed_demo(conn, write_media=False)
        conn.execute(text('''INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            SELECT :org,:class,:child,CURRENT_DATE,:body,:author FROM generate_series(1,510)'''),
            {'org': seed.ORG, 'class': seed.CLASS_STAR, 'child': seed.CHILD, 'author': seed.TEACHER, 'body': '가'*500})
        before = {target: list(conn.execute(text(f'SELECT "{target[1]}" FROM "{target[0]}" ORDER BY "{target[1]}" NULLS FIRST')))
                  for target in migration().FIELDS}
    command.upgrade(alembic_config, 'head')
    with db_engine.connect() as conn:
        for table, column in migration().FIELDS:
            stored = list(conn.scalars(text(f'SELECT "{column}" FROM "{table}"')))
            assert all(value is None or value.startswith('enc:v1:') for value in stored)
            restored = [decrypt(value, field=f'{table}.{column}') for value in stored]
            assert Counter(restored) == Counter(r[0] for r in before[(table, column)])
    command.downgrade(alembic_config, '0050')
    with db_engine.connect() as conn:
        for table, column in migration().FIELDS:
            assert list(conn.execute(text(f'SELECT "{column}" FROM "{table}" ORDER BY "{column}" NULLS FIRST'))) == before[(table, column)]
    command.upgrade(alembic_config, 'head')


def test_migration_requires_keys_even_for_empty_database(db_engine, alembic_config, monkeypatch):
    command.upgrade(alembic_config, 'head')
    command.downgrade(alembic_config, '0050')
    with db_engine.begin() as conn:
        conn.execute(text('TRUNCATE organizations CASCADE'))
    try:
        with monkeypatch.context() as patch:
            for name in ('PII_KEYS', 'PII_ACTIVE_KEY', 'PII_INDEX_KEY'):
                patch.delenv(name, raising=False)
            reset_keyring()
            with pytest.raises(RuntimeError, match='PII_KEYS'):
                command.upgrade(alembic_config, '0053')
    finally:
        reset_keyring()
        keyring()
        command.upgrade(alembic_config, 'head')


def test_all_text_columns_cover_business_seeds_and_raw_storage(seeded_db, monkeypatch):
    from datetime import date
    from uuid import uuid4

    from app.modules.documents.documents import store_public
    from app.modules.orchestration import store
    from app.modules.orchestration.interfaces import Hold, HoldCode, Incident, Scope
    from db.seeds import care_notes, consultations, daily_records, documents, history, memories

    monkeypatch.setattr(memories.embedding, 'embed', lambda texts: [[1.0] + [0.0]*1023 for _ in texts])
    with seeded_db.begin() as conn:
        for seeder in (documents.seed_documents, memories.seed_memories, care_notes.seed_care_notes, daily_records.seed_daily_records, consultations.seed_consultations):
            seeder(conn)
        history.seed_history(conn, write_media=False)
        scope = Scope(seed.ORG, seed.CLASS_STAR, seed.PARENT, date.today(), seed.TEACHER, seed.CHILD, seed.PARENT)
        incident = Incident(seed.ORG, uuid4(), 'request', seed.REQUEST_COUGH, 1, 'inquiry', scope, '[TEST]')
        root = store.enqueue(conn, seed.ORG, incident)
        store.add_hold(conn, seed.ORG, root, Hold(HoldCode.ANSWER_GAP, '[TEST] 보류 사유'))
        store_public(conn, seed.ORG, 'public_data', '[TEST] 자료 제목', 'https://example.invalid/개인주소',
                     '2026-12-17T00:00:00Z', '[TEST] 위치', '[TEST] 자료 내용')
        conn.execute(pii_text('UPDATE consultation_notes SET failure_reason=:value',
                             writes={'value': 'consultation_notes.failure_reason'}), {'value': '[TEST] 실패 사유'})
        conn.execute(pii_text('UPDATE approvals SET reason_text=:value',
                             writes={'value': 'approvals.reason_text'}), {'value': '[TEST] 결정 사유'})
        for table, column in migration().FIELDS:
            values = list(conn.scalars(text(f'SELECT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL')))
            assert values, (table, column)
            assert all(value.startswith('enc:v1:') for value in values), (table, column)
            assert all(isinstance(decrypt(value, field=f'{table}.{column}'), str) for value in values)


def test_restore_reapplies_deletion_as_encrypted_empty_values(seeded_db):
    from app.maintenance.after_restore import apply

    with seeded_db.begin() as conn:
        args = {'org': seed.ORG, 'user': seed.PARENT, 'class': seed.CLASS_STAR, 'child': seed.CHILD, 'value': '[TEST] 복원 표지'}
        post = conn.scalar(pii_text("INSERT INTO feed_posts(org_id,lane,author_id,body) VALUES (:org,'org',:user,:value) RETURNING id",
                                   writes={'value': 'feed_posts.body'}), args)
        comment = conn.scalar(pii_text('INSERT INTO feed_comments(org_id,post_id,author_id,body) VALUES (:org,:post,:user,:value) RETURNING id',
                                      writes={'value': 'feed_comments.body'}), dict(args, post=post))
        record = conn.scalar(pii_text('''INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:class,:child,CURRENT_DATE,:value,:user) RETURNING id''', writes={'value': 'daily_records.body'}), args)
        memory = conn.scalar(pii_text("INSERT INTO memories(org_id,owner_id,kind,content) VALUES (:org,:user,'tone',:value) RETURNING id",
                                     writes={'value': 'memories.content'}), args)
        at = conn.scalar(text('SELECT clock_timestamp()'))
        payload = dict(posts_deleted=[], posts_hidden=[], withdrawn_children=[], events=[],
                       memories_deleted=[dict(id=memory, org_id=seed.ORG, deleted_at=at)],
                       comments_deleted=[dict(id=comment, org_id=seed.ORG, deleted_at=at)],
                       records_deleted=[dict(id=record, org_id=seed.ORG, deleted_at=at)])
        first = apply(conn, payload)
        second = apply(conn, payload)
        for name in ('memories_deleted', 'comments_deleted', 'records_deleted'):
            assert (first[name], second[name]) == (1, 0)
        for table, column, key, expected in [('memories', 'content', memory, ''), ('feed_comments', 'body', comment, '(지운 글)'), ('daily_records', 'body', record, '')]:
            token = conn.scalar(text(f'SELECT {column} FROM {table} WHERE id=:id'), {'id': key})
            assert token.startswith('enc:v1:') and decrypt(token, field=f'{table}.{column}') == expected
