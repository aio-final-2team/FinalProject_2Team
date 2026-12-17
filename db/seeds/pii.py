"""옛 마이그레이션 재현 시드만 저장 형식을 스키마로 구별해요."""

from sqlalchemy import text

from app.core.field_crypto import encrypt


def name_value(connection, value, field):
    encrypted_schema = connection.scalar(text("""SELECT atttypid='text'::regtype
        FROM pg_attribute WHERE attrelid=to_regclass('children') AND attname='birth_date' AND NOT attisdropped"""))
    if encrypted_schema:
        return encrypt(value.isoformat() if hasattr(value, "isoformat") else value, field=field)
    # 0050 이전 스키마의 왕복 시험에만 평문을 써요. 제품 읽기에는 이 경로가 없어요.
    return value
