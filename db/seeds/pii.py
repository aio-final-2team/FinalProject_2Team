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
