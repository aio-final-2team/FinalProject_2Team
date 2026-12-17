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
    for table, column in FIELDS:
        keys = ("card_id", "chunk_id") if table == "card_evidence" else ("id",)
        last = None
        while True:
            predicate = ("WHERE (" + ",".join(keys) + ")>(" +
                         ",".join(f":last{i}" for i in range(len(keys))) + ")") if last else ""
            rows = connection.execute(text(f'SELECT {",".join(keys)},"{column}" FROM "{table}" '
                f'{predicate} ORDER BY {",".join(keys)} LIMIT 500 FOR UPDATE'),
                {f"last{i}": last[key] for i, key in enumerate(keys)} if last else {}).mappings().all()
            if not rows:
                break
            connection.execute(text(f'UPDATE "{table}" SET "{column}"=:value WHERE ' +
                " AND ".join(f"{key}=:{key}" for key in keys)),
                [{**{key: row[key] for key in keys}, "value": transform(row[column], field=f"{table}.{column}")}
                 for row in rows])
            last = rows[-1]


# API의 원문 길이 검증은 그대로 유지해요. DB 검사도 예전 평문과 새 암호문을 구별해요.
CHECKS = (
    ("daily_records", "body", "char_length(body) <= 500"),
    ("feed_posts", "body", "char_length(body) BETWEEN 1 AND 2000 AND btrim(body) <> ''"),
    ("feed_comments", "body", "char_length(body) BETWEEN 1 AND 1000 AND btrim(body) <> ''"),
    ("class_meetups", "title", "char_length(title) BETWEEN 1 AND 100 AND btrim(title) <> ''"),
    ("class_meetups", "place", "char_length(place) BETWEEN 1 AND 300 AND btrim(place) <> ''"),
)


def _checks(encrypted):
    for table, column, predicate in CHECKS:
        name = f"{table}_{column}_check"
        op.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT "{name}"')
        if encrypted:
            predicate = f"({predicate}) OR starts_with({column}, 'enc:v1:')"
        op.execute(f'ALTER TABLE "{table}" ADD CONSTRAINT "{name}" CHECK ({predicate})')


def upgrade():
    keyring()
    _checks(True)
    _convert(encrypt)


def downgrade():
    keyring()
    _convert(decrypt)
    _checks(False)
