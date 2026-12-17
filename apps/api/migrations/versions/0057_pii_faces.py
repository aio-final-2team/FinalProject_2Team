"""얼굴 특징값을 컬럼별 AAD로 암호화하고 원본 길이를 검증해요."""

from alembic import op
from sqlalchemy import text

from app.core.field_crypto import decrypt_bytes, encrypt_bytes, keyring

revision = "0057"
down_revision = "0037"
branch_labels = None
depends_on = None

# pii_fields.FIELDS의 이 revision 시점 bytes 목록. 이후 SSOT 변경으로 옛 이전을 바꾸지 않아요.
FIELDS = (("class_photo_faces", "embedding"), ("face_gallery", "embedding"))
ENCRYPTED_CHECK = """CASE
    WHEN embedding IS NULL THEN true
    WHEN octet_length(embedding) BETWEEN 2082 AND 2336 THEN
        substring(embedding FROM 1 FOR 4) = decode('59434531', 'hex')
        AND get_byte(embedding, 4) BETWEEN 1 AND 255
        AND octet_length(embedding) = 2081 + get_byte(embedding, 4)
    ELSE false END"""


def convert(encrypting):
    keyring()  # 빈 DB에서도 세 키 환경 변수가 없으면 실패해요.
    connection = op.get_bind()
    connection.execute(text("LOCK TABLE class_photo_faces, face_gallery IN ACCESS EXCLUSIVE MODE"))
    for table, column in FIELDS:
        constraint = f"{table}_{column}_check"
        op.drop_constraint(constraint, table, type_="check")
        for row in connection.execute(text(f'SELECT id,"{column}" FROM "{table}" WHERE "{column}" IS NOT NULL')).mappings():
            value = bytes(row[column])
            field = f"{table}.{column}"
            if not encrypting:
                value = decrypt_bytes(value, field=field)
            if len(value) != 2048:
                raise ValueError("얼굴 특징값은 512차원 float32여야 해요")
            if encrypting:
                value = encrypt_bytes(value, field=field)
            connection.execute(text(f'UPDATE "{table}" SET "{column}"=:value WHERE id=:id'),
                               dict(value=value, id=row["id"]))
        op.create_check_constraint(constraint, table, ENCRYPTED_CHECK if encrypting else "octet_length(embedding)=2048")


def upgrade():
    convert(True)


def downgrade():
    convert(False)
