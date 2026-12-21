"""0053 두 번째 배치 실패는 앞 배치·제약·리비전까지 원복해요."""

import pytest
from alembic import command
from sqlalchemy import text

from app.core import field_crypto as crypto
from app.mock import seed
from tests.integration.db.test_pii_texts import migration


def snapshot(engine):
    with engine.connect() as conn:
        return (
            conn.scalar(text('SELECT version_num FROM alembic_version')),
            list(conn.execute(text("SELECT conrelid::regclass::text,conname,pg_get_constraintdef(oid) "
                                   "FROM pg_constraint WHERE contype='c' ORDER BY 1,2"))),
            {f'{table}.{column}': list(conn.execute(text(f'SELECT "{column}" FROM "{table}" ORDER BY "{column}" NULLS FIRST')))
             for table, column in migration().FIELDS},
        )


@pytest.mark.parametrize('direction', ['upgrade', 'downgrade'])
def test_second_batch_failure_rolls_back_everything(seeded_db, alembic_config, monkeypatch, direction):
    from app.core.pii_fields import pii_text
    from app.modules.documents import embedding

    monkeypatch.setattr(embedding, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "embed", lambda values: [[1.0] + [0.0] * 1023 for _ in values])

    with seeded_db.begin() as conn:
        conn.execute(pii_text('''INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            SELECT :org,:class,:child,CURRENT_DATE,:body,:author FROM generate_series(1,510)''',
            writes={'body': 'daily_records.body'}),
            dict(org=seed.ORG, **{'class': seed.CLASS_STAR}, child=seed.CHILD, body='[TEST] 배치 원복', author=seed.TEACHER))
    command.downgrade(alembic_config, '0052')
    if direction == 'downgrade':
        command.upgrade(alembic_config, '0053')
    before = snapshot(seeded_db)
    name = 'encrypt' if direction == 'upgrade' else 'decrypt'
    original = getattr(crypto, name)
    count = 0

    def fail(value, *, field):
        nonlocal count
        if field == 'daily_records.body':
            count += 1
            if count == 501:
                raise RuntimeError('[TEST] second batch')
        return original(value, field=field)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(crypto, name, fail)
            with pytest.raises(RuntimeError, match='second batch'):
                getattr(command, direction)(alembic_config, '0053' if direction == 'upgrade' else '0052')
        assert count == 501
        assert snapshot(seeded_db) == before
    finally:
        command.upgrade(alembic_config, 'head')
