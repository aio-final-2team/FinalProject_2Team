"""연락처를 암호화하고 별도 검색값으로 중복과 조회를 유지해요."""

from alembic import op
from sqlalchemy import text

from app.core.field_crypto import blind_index, decrypt, encrypt, keyring, normalize_phone

revision = "0051"
down_revision = "0050"
branch_labels = depends_on = None

# 작성 시점 SSOT를 고정해요. 카카오 ID는 기존 SQL 동등 비교처럼 대소문자를 구분해요.
FIELDS = (("accounts", "phone", "phone_index", "phone"),
          ("accounts", "kakao_id", "kakao_id_index", "exact"),
          ("phone_verifications", "phone", "phone_index", "phone"),
          ("invites", "phone", "phone_index", "phone"))


def _convert(up):
    connection = op.get_bind()
    for table, column, index, normalizer in FIELDS:
        last = None
        while True:
            rows = connection.execute(text(f'SELECT id,"{column}" FROM "{table}" '
                'WHERE (CAST(:last AS uuid) IS NULL OR id>CAST(:last AS uuid)) ORDER BY id LIMIT 500'),
                {"last": last}).mappings().all()
            if not rows:
                break
            values = []
            for row in rows:
                value = row[column]
                item = {"id": row["id"], "value": encrypt(value, field=f"{table}.{column}") if up
                        else decrypt(value, field=f"{table}.{column}")}
                if up:
                    item["index"] = blind_index(value, field=f"{table}.{column}",
                                                normalize=normalize_phone if normalizer == "phone" else str)
                values.append(item)
            connection.execute(text(f'UPDATE "{table}" SET "{column}"=:value' +
                                    (f',"{index}"=:index' if up else '') + ' WHERE id=:id'), values)
            last = str(rows[-1]["id"])


def upgrade():
    keyring()
    for table in ("accounts", "phone_verifications", "invites"):
        op.drop_constraint(f"{table}_phone_check", table, type_="check")
    for column in ("phone", "kakao_id"):
        op.drop_constraint(f"accounts_{column}_key", "accounts", type_="unique")
    for table, column, index, _ in FIELDS:
        op.execute(f'ALTER TABLE "{table}" ADD COLUMN "{index}" text')
    _convert(True)
    for table, column, index, _ in FIELDS:
        # 원문·검색값은 함께 NULL이거나 유효한 저장 형식이어야 해요.
        op.create_check_constraint(f"{table}_{column}_check", table,
                                   f"{column} IS NULL OR {column} ~ '^enc:v1:[^:]+:.+$'")
        op.create_check_constraint(f"{table}_{index}_check", table,
                                   f"({column} IS NULL) = ({index} IS NULL) AND ({index} IS NULL OR {index} ~ '^[0-9a-f]{{64}}$')")
        if table != "accounts":
            op.alter_column(table, index, nullable=False)
    for column in ("phone", "kakao_id"):
        # 기존 오류 코드 매핑을 위해 제약 이름은 보존해요.
        op.create_unique_constraint(f"accounts_{column}_key", "accounts", [f"{column}_index"])
    for table in ("phone_verifications", "invites"):
        op.drop_index(f"{table}_phone_time_idx", table_name=table)
        op.execute(f"CREATE INDEX {table}_phone_time_idx ON {table}(phone_index,created_at DESC)")


def downgrade():
    keyring()
    for table, column, index, _ in FIELDS:
        op.drop_constraint(f"{table}_{column}_check", table, type_="check")
        op.drop_constraint(f"{table}_{index}_check", table, type_="check")
    for column in ("phone", "kakao_id"):
        op.drop_constraint(f"accounts_{column}_key", "accounts", type_="unique")
    for table in ("phone_verifications", "invites"):
        op.drop_index(f"{table}_phone_time_idx", table_name=table)
    _convert(False)
    for table, column, index, _ in FIELDS:
        op.drop_column(table, index)
    for table in ("accounts", "phone_verifications", "invites"):
        op.create_check_constraint(f"{table}_phone_check", table, "phone ~ '^010[0-9]{8}$'")
    for column in ("phone", "kakao_id"):
        op.create_unique_constraint(f"accounts_{column}_key", "accounts", [column])
    for table in ("phone_verifications", "invites"):
        op.execute(f"CREATE INDEX {table}_phone_time_idx ON {table}(phone,created_at DESC)")
