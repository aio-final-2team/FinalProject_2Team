"""업무 본문을 기존 응답을 유지하는 암호문으로 변환해요."""

from alembic import op
from sqlalchemy import text

from app.core.field_crypto import decrypt, encrypt, keyring

revision = "0053"
down_revision = "0052"
branch_labels = depends_on = None

# 작성 시점 pii_fields.FIELDS의 본문 목록. 이후 SSOT 변경은 이 이전을 바꾸지 않아요.
FIELDS = (
    ('requests', 'title'),
    ('requests', 'body'),
    ('request_messages', 'body'),
    ('card_evidence', 'quote'),
    ('approvals', 'reason_text'),
    ('notifications', 'title'),
    ('notifications', 'body'),
    ('daily_note_inputs', 'activities'),
    ('daily_note_inputs', 'supplies'),
    ('daily_records', 'body'),
    ('memories', 'content'),
    ('memory_rules', 'rule_text'),
    ('consultation_bookings', 'video_room'),
    ('consultation_notes', 'failure_reason'),
    ('class_meetups', 'title'),
    ('class_meetups', 'place'),
    ('feed_posts', 'body'),
    ('feed_comments', 'body'),
    ('documents', 'title'),
    ('documents', 'source_url'),
    ('document_chunks', 'location'),
    ('agent_holds', 'reason'),
)


def _convert(transform):
    keyring()  # 빈 표에서도 키 누락은 실패해요.
    connection = op.get_bind()
    tables = {table: [col for name, col in FIELDS if name == table] for table, _ in FIELDS}
    for table, columns in tables.items():
        keys = ("card_id", "chunk_id") if table == "card_evidence" else ("id",)
        last = None
        nonnull = " OR ".join(f'"{col}" IS NOT NULL' for col in columns)
        while True:
            predicate = (" AND (" + ",".join(keys) + ")>(" +
                         ",".join(f":last{i}" for i in range(len(keys))) + ")") if last else ""
            selected = ",".join(f'"{col}"' for col in (*keys, *columns))
            rows = connection.execute(text(f'SELECT {selected} FROM "{table}" '
                f'WHERE ({nonnull}){predicate} ORDER BY {",".join(keys)} LIMIT 500 FOR UPDATE'),
                {f"last{i}": last[key] for i, key in enumerate(keys)} if last else {}).mappings().all()
            if not rows:
                break
            assignments = ",".join(f'"{col}"=:{col}' for col in columns)
            connection.execute(text(f'UPDATE "{table}" SET {assignments} WHERE ' +
                " AND ".join(f"{key}=:{key}" for key in keys)),
                [{**{key: row[key] for key in keys}, **{
                    col: transform(row[col], field=f"{table}.{col}") if row[col] is not None else None
                    for col in columns}} for row in rows])
            last = rows[-1]


# downgrade에서 복원할 원래 평문 제약이에요. 원문 검증은 앱·API가 맡아요.
CHECKS = (
    ("daily_records", "body", "char_length(body) <= 500"),
    ("feed_posts", "body", "char_length(body) BETWEEN 1 AND 2000 AND btrim(body) <> ''"),
    ("feed_comments", "body", "char_length(body) BETWEEN 1 AND 1000 AND btrim(body) <> ''"),
    ("class_meetups", "title", "char_length(title) BETWEEN 1 AND 100 AND btrim(title) <> ''"),
    ("class_meetups", "place", "char_length(place) BETWEEN 1 AND 300 AND btrim(place) <> ''"),
)


def upgrade():
    keyring()
    for table, column, _ in CHECKS:
        op.drop_constraint(f"{table}_{column}_check", table, type_="check")
    # 0052 카탈로그의 이 22개 컬럼에는 비NULL DEFAULT가 없어요(회귀 시험으로 고정).
    _convert(encrypt)
    for table, column in FIELDS:
        op.create_check_constraint(f"{table}_{column}_pii_check", table,
            f"{column} IS NULL OR {column} ~ '^enc:v1:[^:]+:.+$'")


def downgrade():
    keyring()
    for table, column in FIELDS:
        op.drop_constraint(f"{table}_{column}_pii_check", table, type_="check")
    _convert(decrypt)
    for table, column, predicate in CHECKS:
        op.create_check_constraint(f"{table}_{column}_check", table, predicate)
