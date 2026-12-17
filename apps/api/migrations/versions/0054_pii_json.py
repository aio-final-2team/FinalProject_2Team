"""업무 JSON과 legacy 진행 상태를 같은 트랜잭션에서 보호해요."""

import json

from alembic import op
from sqlalchemy import text

from app.core.field_crypto import blind_index, keyring
from app.core.pii_fields import PiiField, decode_value, encode_value

revision = "0054"
down_revision = "0053"
branch_labels = depends_on = None

# 작성 시점 SSOT의 복사본. 향후 컬럼/공개 경로 추가가 옛 이전을 바꾸지 않아요.
FIELDS = (
    PiiField("requests", "care_detail", "json", json_keys=('*', '!pickup_guardian_id')),
    PiiField("daily_note_inputs", "child_memos", "json", json_keys=('*', '!*.child_id')),
    PiiField("daily_note_inputs", "activity_items", "json", json_keys=('*', '!*.cover_photo_id', '!*.photo_ids')),
    PiiField("daily_notes", "content", "json", json_keys=('*', '!items.*.source.document_id', '!items.*.source.request_id', '!items.*.source.photo_id')),
    PiiField("daily_notes", "ai_original", "json", json_keys=('*', '!items.*.source.document_id', '!items.*.source.request_id', '!items.*.source.photo_id')),
    PiiField("daily_notes", "open_checks", "json", json_keys=('*', '!*.id', '!*.request_id')),
    PiiField("cards", "draft", "json", json_keys=('*', '!request_id', '!child_id', '!document_id', '!evidence_ids',
        '!note_evidence.*.note_id', '!record_evidence.*.record_id', '!care_evidence.*.request_id',
        '!evidence.*.chunk_id', '!evidence.*.document_id', '!slots.*.id', '!slots.*.room_id')),
    PiiField("cards", "check_result", "json", json_keys=('*', '!request_id', '!document_id', '!evidence_ids', '!issues.*.chunk_id')),
    PiiField("approvals", "edited_content", "json", json_keys=('*', '!request_id', '!child_id', '!document_id')),
    PiiField("memories", "structured", "json", json_keys=('*', '!request_id', '!replaces', '!superseded_by')),
    PiiField("memory_rules", "rule_json", "json", json_keys=('*',)),
    PiiField("consultation_notes", "content", "json", json_keys=('*',)),
    PiiField("consultation_notes", "ai_original", "json", json_keys=('*',)),
    PiiField("class_missed_reads", "summary", "json", json_keys=('*',)),
    PiiField("agent_holds", "evidence", "json", json_keys=('*', '!*', '!*.document_id', '!*.chunk_id', '!*.request_id', '!*.child_id')),
    PiiField("agent_reviews", "payload", "json", json_keys=('*', '!evidence_ids')),
    PiiField("event_checks", "facts", "json", json_keys=('*', '!*.id', '!*.ids', '!*.document_id')),
    PiiField("event_checks", "conflicts", "json", json_keys=('*', '!*.id', '!*.ids', '!*.document_id')),
    PiiField("event_checks", "event_key", "text", index_column="event_key_index", normalize="identity"),
    PiiField("checkpoints", "checkpoint", "json", json_keys=('*', '!v', '!id', '!channel_versions')),
    PiiField("checkpoints", "metadata", "json", json_keys=('*',)),
    PiiField("checkpoint_blobs", "blob", "bytes"),
    PiiField("checkpoint_writes", "blob", "bytes"),
)


def _convert(decrypting=False):
    keyring()
    conn = op.get_bind()
    convert = decode_value if decrypting else encode_value
    for spec in FIELDS:
        table, column = spec.table, spec.column
        if table.startswith('checkpoint') and not conn.scalar(text('SELECT to_regclass(:table)'), {'table': table}):
            continue  # 아직 legacy를 실행한 적이 없으면 setup이 나중에 빈 표를 만들어요.
        keys = conn.scalars(text("""SELECT a.attname FROM pg_index i
            CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY k(attnum,n)
            JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.attnum
            WHERE i.indrelid=to_regclass(:table) AND i.indisprimary ORDER BY k.n"""), {'table': table}).all()
        if not keys:
            raise RuntimeError('변환할 표에 기본키가 필요해요')
        last = None
        while True:
            predicate = 'WHERE ('+','.join(keys)+')>('+','.join(f':last{i}' for i in range(len(keys)))+')' if last else ''
            rows = conn.execute(text(f'SELECT {",".join(keys)},"{column}","{column}" IS NULL AS _sql_null FROM "{table}" '
                f'{predicate} ORDER BY {",".join(keys)} LIMIT 500 FOR UPDATE'),
                {f'last{i}':last[key] for i,key in enumerate(keys)} if last else {}).mappings().all()
            if not rows:
                break
            for row in rows:
                value = convert(bytes(row[column]) if spec.kind == 'bytes' and row[column] is not None else row[column], spec)
                expression = 'CAST(:value AS jsonb)' if spec.kind == 'json' else ':value'
                params = {key: row[key] for key in keys}
                params['value'] = json.dumps(value, ensure_ascii=False, allow_nan=False) if spec.kind == 'json' and not row['_sql_null'] else value
                if table == 'event_checks' and column == 'event_key' and not decrypting:
                    params['index'] = blind_index(row[column], field=spec.name, normalize=lambda v: v)
                    expression += ',event_key_index=:index'
                conn.execute(text(f'UPDATE "{table}" SET "{column}"={expression} WHERE '+
                                  ' AND '.join(f'{key}=:{key}' for key in keys)), params)
            last = rows[-1]


def upgrade():
    keyring()
    op.execute('ALTER TABLE event_checks ADD COLUMN event_key_index text')
    _convert()
    op.execute('ALTER TABLE event_checks ALTER COLUMN event_key_index SET NOT NULL')
    op.execute('DROP INDEX event_checks_open_idx')
    op.execute('CREATE UNIQUE INDEX event_checks_open_idx ON event_checks(org_id,classroom_id,event_key_index) WHERE has_conflict AND resolved_at IS NULL')


def downgrade():
    keyring()
    _convert(True)
    op.execute('DROP INDEX event_checks_open_idx')
    op.execute('CREATE UNIQUE INDEX event_checks_open_idx ON event_checks(org_id,classroom_id,event_key) WHERE has_conflict AND resolved_at IS NULL')
    op.execute('ALTER TABLE event_checks DROP COLUMN event_key_index')
