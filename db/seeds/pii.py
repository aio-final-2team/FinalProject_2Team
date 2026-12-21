"""옛 마이그레이션 재현 시드만 저장 형식을 스키마로 구별해요."""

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
    from app.core.pii_fields import pii_text
    revision = connection.scalar(text('SELECT version_num FROM alembic_version'))
    if revision is None:
        raise RuntimeError('시드 전에 마이그레이션 버전을 확정해 주세요')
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
        reads=('document_chunks.location', 'documents.title'))).mappings()
    matches = [dict(row) for row in rows if row['title'] == title
               and (location is None or row['location'] == location)
               and (contains is None or contains in row['content'])]
    if len(matches) > 1 and contains is None:
        raise ValueError('준비할 문단이 한 건이어야 해요')
    return next(iter(matches), None)
