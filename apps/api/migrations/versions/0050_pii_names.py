"""이름·생일의 기존 행을 키가 필요한 암호문으로 바꿔요."""

from alembic import op
from sqlalchemy import text

from app.core.field_crypto import decrypt, encrypt, keyring

revision = "0050"
down_revision = "0037"
branch_labels = None
depends_on = None

# 0050 작성 시점 SSOT의 이름·생일 목록. 이후 목록 변경으로 과거 이전을 바꾸지 않아요.
FIELDS = (("children", "display_name"), ("children", "birth_date"),
          ("users", "display_name"), ("accounts", "display_name"))


def _convert(transform):
    connection = op.get_bind()
    for table, column in FIELDS:
        # 키는 UUID이며 전량을 메모리에 올리지 않고 같은 트랜잭션 안에서 나눠 읽어요.
        last = None
        while True:
            rows = connection.execute(text(f'SELECT id,"{column}" FROM "{table}" '
                'WHERE (CAST(:last AS uuid) IS NULL OR id>CAST(:last AS uuid)) ORDER BY id LIMIT 500'),
                {"last": last}).mappings().all()
            if not rows:
                break
            connection.execute(text(f'UPDATE "{table}" SET "{column}"=:value WHERE id=:id'),
                [{"id": row["id"], "value": transform(row[column], field=f"{table}.{column}")} for row in rows])
            last = str(rows[-1]["id"])


def upgrade():
    keyring()  # 빈 DB도 키가 없으면 실패해야 해요.
    op.execute("LOCK TABLE accounts, children, users IN SHARE ROW EXCLUSIVE MODE")
    op.execute("ALTER TABLE children ALTER COLUMN birth_date TYPE text USING to_char(birth_date,'YYYY-MM-DD')")
    _convert(encrypt)
    for table, column in FIELDS:
        op.create_check_constraint(f"{table}_{column}_check", table,
                                   f"{column} IS NULL OR {column} ~ '^enc:v1:[^:]+:.+$'")


def downgrade():
    keyring()
    op.execute("LOCK TABLE accounts, children, users IN SHARE ROW EXCLUSIVE MODE")
    for table, column in FIELDS:
        op.drop_constraint(f"{table}_{column}_check", table, type_="check")
    _convert(decrypt)
    op.execute("ALTER TABLE children ALTER COLUMN birth_date TYPE date USING birth_date::date")
