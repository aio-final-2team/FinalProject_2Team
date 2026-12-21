"""옛 마이그레이션 재현 시드만 저장 형식을 스키마로 구별해요."""

import json

from sqlalchemy import text

from app.core.field_crypto import encrypt
from app.core.pii_fields import index_value, read_value, write_row


def name_value(connection, value, field):
    encrypted_schema = connection.scalar(text("""SELECT atttypid='text'::regtype
        FROM pg_attribute WHERE attrelid=to_regclass('children') AND attname='birth_date' AND NOT attisdropped"""))
    if encrypted_schema:
        return encrypt(value.isoformat() if hasattr(value, "isoformat") else value, field=field)
    # 0050 이전 스키마의 왕복 시험에만 평문을 써요. 제품 읽기에는 이 경로가 없어요.
    return value


def contacts_schema(connection):
    return bool(connection.scalar(text("""SELECT EXISTS(SELECT 1 FROM pg_attribute
        WHERE attrelid=to_regclass('accounts') AND attname='phone_index' AND NOT attisdropped)""")))


def contact_values(connection, row, table):
    columns = tuple(item for item in row if item in ("phone", "kakao_id"))
    return write_row(row, table, *columns) if columns and contacts_schema(connection) else dict(row)


def phone_lookup(connection, value, table):
    return ("phone_index", index_value(value, f"{table}.phone")) if contacts_schema(connection) else ("phone", value)


def phone_value(connection, value):
    return read_value(value, "accounts.phone") if contacts_schema(connection) else value


def seed_text(connection, statement, **codec):
    """0053 이전을 재현하는 시드만 당시 저장 형식을 써요. 앱 읽기는 항상 strict예요."""
    from app.core.pii_fields import field_spec, pii_json, pii_text
    revision = connection.scalar(text('SELECT version_num FROM alembic_version'))
    if revision is None:
        raise RuntimeError('시드 전에 마이그레이션 버전을 확정해 주세요')
    codec = dict(codec)
    search_fields = {'document_chunks.content', 'saved_answers.question', 'saved_answers.answer'}
    if int(revision) < 56:
        codec['reads'] = tuple(i for i in codec.get('reads', ()) if (i.partition('=')[2] or i) not in search_fields)
        codec['writes'] = {k: v for k, v in codec.get('writes', {}).items() if v not in search_fields}
    if int(revision) >= 54:
        return pii_json(statement, **codec)
    codec = dict(codec)
    codec['reads'] = tuple(item for item in codec.get('reads', ())
                          if field_spec(item.partition('=')[2] or item).kind != 'json' and (item.partition('=')[2] or item) not in ('event_checks.event_key', 'daily_note_revisions.activities'))
    codec['writes'] = {name: field for name, field in codec.get('writes', {}).items()
                       if field_spec(field).kind != 'json' and field not in ('event_checks.event_key', 'daily_note_revisions.activities')}
    if int(revision) >= 53:
        return pii_text(statement, **codec)
    return text(statement).bindparams(**codec.get('defaults', {}))


def copy_params(values, **sources):
    """같은 원문을 다른 AAD의 두 컬럼에 넣는 fixture의 바인딩을 나눠요."""
    return dict(values, **{target: values[source] for target, source in sources.items()})


def fixture_document_ids(connection, title):
    """암호화한 제목을 쓰는 직접 DB 준비 코드의 같은 자료들을 찾아요."""
    return [row.id for row in connection.execute(seed_text(connection,
        'SELECT id,title FROM documents', reads=('documents.title',))) if row.title == title]


def fixture_document_id(connection, title):
    return next(iter(fixture_document_ids(connection, title)), None)


def fixture_chunk(connection, title, location=None, contains=None):
    rows = connection.execute(seed_text(connection, '''SELECT ch.id,ch.content,ch.location,d.title
        FROM document_chunks ch JOIN documents d ON d.id=ch.document_id ORDER BY ch.id''',
        reads=('document_chunks.location', 'documents.title', 'document_chunks.content'))).mappings()
    matches = [dict(row) for row in rows if row['title'] == title
               and (location is None or row['location'] == location)
               and (contains is None or contains in row['content'])]
    if len(matches) > 1 and contains is None:
        raise ValueError('준비할 문단이 한 건이어야 해요')
    return next(iter(matches), None)


def fixture_json_rewrite(connection, field, where, params, transform):
    """직접 DB 준비 코드에서 원문 JSON 연산을 적용한 뒤 다시 보호해요."""
    from app.core.pii_fields import field_spec
    spec = field_spec(field)
    rows = connection.execute(seed_text(connection,
        f'SELECT id,{spec.column} FROM {spec.table} WHERE {where} FOR UPDATE', reads=(field,)), params).all()
    for key, value in rows:
        updated = transform(value, params)
        connection.execute(seed_text(connection, f'UPDATE {spec.table} SET {spec.column}=CAST(:value AS jsonb) WHERE id=:id',
                                     writes={'value': field}), dict(id=key, value=json.dumps(updated)))


def seed_event_query(connection, statement, **kwargs):
    from app.core.pii_fields import event_query
    if int(connection.scalar(text('SELECT version_num FROM alembic_version'))) >= 55:
        return event_query(statement, **kwargs)
    return text(statement.replace("jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail", "detail"))


def seed_event_write(connection, statement, params, *, returning=False):
    from app.core.pii_fields import event_write
    if int(connection.scalar(text('SELECT version_num FROM alembic_version'))) >= 55:
        return event_write(connection, statement, params, returning=returning)
    old = statement.replace("jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail", 'detail')
    old = old.replace(',secure_detail', '').replace(',:secure_detail', '')
    return connection.execute(text(old), params)


def fixture_event_rows(connection, where='TRUE', params=None):
    return [dict(row) for row in connection.execute(seed_event_query(connection,
        "SELECT id,org_id,actor_id,action,actor_type,card_id,created_at,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE "+where), params or {}).mappings()]


def fixture_event_remove_keys(connection, where, keys):
    """과거 이력 준비의 JSON 키 삭제를 복원한 상세에 적용해요."""
    from app.core.pii_fields import event_params
    for row in fixture_event_rows(connection, where):
        detail = {key: value for key, value in row['detail'].items() if key not in keys}
        connection.execute(text('UPDATE events SET detail=CAST(:detail AS jsonb),secure_detail=:secure_detail WHERE id=:id'),
                           event_params({'id': row['id'], 'detail': detail}))
