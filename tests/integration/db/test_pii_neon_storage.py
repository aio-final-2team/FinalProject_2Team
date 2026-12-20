"""0053 형식 제약·NULL 배치·PG 정규화와 복원 순서를 확인해요."""

from collections import Counter

import pytest
from alembic import command
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from app.mock import seed
from tests.integration.db.test_pii_texts import migration


@pytest.fixture(autouse=True)
def fake_migration_vectors(monkeypatch):
    from app.modules.documents import embedding
    monkeypatch.setattr(embedding, 'embed', lambda texts: [[1.0] + [0.0]*1023 for _ in texts])


def test_python_normalization_matches_postgres(seeded_db):
    from app.modules.memories.memories import _normalized_content

    samples = ['한 글, 문장!', 'Hello, world.', '가\t나\n다', '😀웃어요🎉', 'Ａ，Ｂ。',
               'a_b-c', "'따옴표'", 'a/b\\c', 'a:b;c', '(괄호)[대괄호]', 'a+b=1',
               '가격₩100©', '１２３４', '0١²Ⅲ', '\u00a0가\u2007나\u202f', '\r\v\f',
               'e\u0301', '\u0345', 'a\u200db', '\ue000', '\x1c남김', '', '…—“따옴표”', '아이👩‍👧']
    with seeded_db.connect() as conn:
        for value in samples:
            # 합성 표본만 PG에 보내 기존 규칙과 비교해요. 제품 원문은 보내지 않아요.
            expected = conn.scalar(text("SELECT regexp_replace(:value,'[[:space:][:punct:]]','','g')"), {'value': value})
            assert _normalized_content(value) == expected, repr(value)


def test_all_columns_reject_plaintext_and_have_no_plain_defaults(seeded_db, alembic_config):
    command.downgrade(alembic_config, '0052')
    try:
        with seeded_db.connect() as conn:
            for table, col in migration().FIELDS:
                assert conn.scalar(text('''SELECT pg_get_expr(d.adbin,d.adrelid) FROM pg_attrdef d
                    JOIN pg_attribute a ON (a.attrelid,a.attnum)=(d.adrelid,d.adnum)
                    WHERE a.attrelid=to_regclass(:table) AND a.attname=:col'''), dict(table=table, col=col)) is None
        command.upgrade(alembic_config, '0053')
        with seeded_db.begin() as conn:
            for table, col in migration().FIELDS:
                # 빈 표도 CHECK 정의가 존재하고 VALID임을 따로 확인해요.
                check = conn.execute(text('''SELECT convalidated,pg_get_constraintdef(oid) FROM pg_constraint
                    WHERE conrelid=to_regclass(:table) AND conname=:name'''),
                    dict(table=table, name=f'{table}_{col}_pii_check')).one()
                assert check[0] and '^enc:v1:[^:]+:.+$' in check[1]
                conn.execute(text(f'CREATE TEMP TABLE pii_probe ("{col}" text, {check[1]}) ON COMMIT DROP'))
                for invalid in ('[TEST] plaintext', 'enc:v1:', 'enc:v1:k:'):
                    with pytest.raises(IntegrityError), conn.begin_nested():
                        conn.execute(text(f'INSERT INTO pii_probe("{col}") VALUES (:value)'), {'value': invalid})
                conn.execute(text('DROP TABLE pii_probe'))

    finally:
        command.upgrade(alembic_config, 'head')


def test_migration_groups_columns_and_skips_null_only_rows(seeded_db, alembic_config):
    with seeded_db.begin() as conn:
        conn.execute(text('INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id) '
                          "VALUES (:org,:room,'2001-01-01',:author)"),
                     dict(org=seed.ORG, room=seed.CLASS_STAR, author=seed.TEACHER))
    command.downgrade(alembic_config, '0052')
    updated = Counter()

    def count(conn, cursor, statement, params, context, many):
        if statement.startswith('UPDATE "'):
            table = statement.split('"')[1]
            updated[table] += cursor.rowcount

    # Alembic은 별도 연결을 만들므로 SQLAlchemy Engine 공통 이벤트로 관측해요.
    from sqlalchemy.engine import Engine
    event.listen(Engine, 'after_cursor_execute', count)
    try:
        command.upgrade(alembic_config, '0053')
    finally:
        event.remove(Engine, 'after_cursor_execute', count)
        command.upgrade(alembic_config, 'head')
    with seeded_db.connect() as conn:
        assert updated['requests'] == conn.scalar(text('SELECT count(*) FROM requests'))
        assert updated['daily_note_inputs'] == conn.scalar(text('SELECT count(*) FROM daily_note_inputs '
                                                               'WHERE activities IS NOT NULL OR supplies IS NOT NULL'))


def test_restore_refuses_pre_text_schema(seeded_db, alembic_config):
    from app.maintenance.after_restore import apply

    command.downgrade(alembic_config, '0052')
    try:
        with seeded_db.begin() as conn, pytest.raises(RuntimeError, match='0053'):
            apply(conn, {})
    finally:
        command.upgrade(alembic_config, 'head')


def test_composite_rotation_batches_and_null_skip(seeded_db, monkeypatch):
    import base64
    import os
    from sqlalchemy.engine import Engine
    from app.core import field_crypto as crypto
    from app.core.pii_fields import PiiField, pii_text
    from app.maintenance import pii_rotate

    with seeded_db.begin() as conn:
        source = conn.execute(text('SELECT * FROM document_chunks ORDER BY id LIMIT 1')).mappings().one()
        chunks = conn.scalars(text('''INSERT INTO document_chunks(document_id,org_id,chunk_index,location,content)
            SELECT document_id,org_id,90000+i,location,content FROM document_chunks
            CROSS JOIN generate_series(1,501) i WHERE id=:id RETURNING id'''), dict(id=source['id'])).all()
        card = conn.scalar(text("INSERT INTO cards(org_id,request_id,kind) VALUES (:org,:request,'reply_draft') RETURNING id"),
                           dict(org=seed.ORG, request=seed.REQUEST_COUGH))
        conn.execute(pii_text('''INSERT INTO card_evidence(card_id,org_id,chunk_id,rank,quote)
            VALUES (:card,:org,:chunk,1,:quote)''', writes={'quote': 'card_evidence.quote'}),
            [dict(card=card, org=seed.ORG, chunk=chunk, quote='[TEST] 복합키') for chunk in chunks])
        conn.execute(text('UPDATE card_evidence SET quote=NULL WHERE chunk_id=:chunk'), {'chunk': chunks[0]})
    monkeypatch.setattr(pii_rotate, 'FIELDS', (PiiField('card_evidence', 'quote', 'text'),))
    monkeypatch.setenv('PII_KEYS', os.environ['PII_KEYS'] + ',next:' + base64.b64encode(b'N'*32).decode())
    monkeypatch.setenv('PII_ACTIVE_KEY', 'next')
    crypto.reset_keyring()
    null_updates = []

    def capture(conn, cursor, statement, params, context, many):
        if statement.startswith('UPDATE "card_evidence"') and params.get('value') is None:
            null_updates.append(params)

    event.listen(Engine, 'before_cursor_execute', capture)
    try:
        with seeded_db.begin() as conn:
            result = pii_rotate.rotate_database(conn, batch_size=500)
            assert result['rotated'] >= 500
            values = conn.scalars(text('SELECT quote FROM card_evidence WHERE chunk_id=ANY(:ids)'), {'ids': chunks}).all()
            assert values.count(None) == 1
            assert all(value is None or value.startswith('enc:v1:next:') for value in values)
            assert all(value is None or crypto.decrypt(value, field='card_evidence.quote') == '[TEST] 복합키' for value in values)
        assert not null_updates
    finally:
        event.remove(Engine, 'before_cursor_execute', capture)
        crypto.reset_keyring()
