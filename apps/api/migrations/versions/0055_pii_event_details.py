"""이력의 연결 ID·결과 코드와 암호화한 화면 상세를 분리해요."""

import json
from uuid import UUID

from alembic import op
import sqlalchemy as sa

from app.core.field_crypto import decrypt, encrypt, keyring
from app.core.pii_fields import PiiField

revision = '0055'
down_revision = '0054'
branch_labels = depends_on = None
FIELDS = (PiiField('events', 'secure_detail', 'text'),)
# 이 판의 공개 정책은 이후 SSOT 변경으로 달라지지 않아요.
IDS = frozenset('input_version target_id recipient_id consent_id batch_id shared_check event_incident event_version event_dispatch event_attempt pending_check from to followup_request_id face_id request_id card_id daily_note_id input_id child_id classroom_id document_id chunk_id notification_id review_id dispatch_id incident_id message_id hold_id replaces post_id comment_id photo_id meetup_id run_id slot_id resource_id trace_id card_version draft_version review_version version'.split())
CODES = {"record_only": (True,), "feature": ("daily_note", "reply", "consultation_note", "consultation_slots", "face_enrollment"), "tool": ("guardian_delivery", "photo_analysis", "staff_ask", "photo_group_review"), "dispatch_status": ("open", "done", "held", "escalated", "failed"), "started_design": ("a", "legacy"), 'scope_notice_kind': ('payment', 'others_privacy', 'other_family', 'other_teacher', 'harmful_request'), 'withdrawn': (True,), 'handoff_reason': ('ai_timeout', 'ai_failed', 'card_missing', 'write_failed', 'check_failed'), 'review_action': ('recheck', 'release', 'dismiss', 'link'),
         'outcome': ('superseded',), 'code': ('UPSTREAM_UNAVAILABLE', 'DELIVERY_FAILED', 'RECIPIENT_UNAVAILABLE')}


def split(detail):
    public, private = {}, {}
    if not isinstance(detail, dict):
        raise ValueError('이력 상세는 객체여야 해요')
    for name, value in detail.items():
        valid = value is None or type(value) is int
        if isinstance(value, str):
            try:
                UUID(value)
                valid = True
            except ValueError:
                valid = name == 'message_id' and value.isascii() and value.isdecimal()
        allowed = name in IDS and valid
        allowed = allowed or (name in CODES and type(value) is type(CODES[name][0]) and value in CODES[name])
        (public if allowed else private)[name] = value
    return public, private


def convert(connection, decrypting=False):
    last = None
    while True:
        predicate = 'WHERE id>:last' if last is not None else ''
        rows = connection.execute(sa.text('SELECT id,detail'+(',secure_detail' if decrypting else '')+
                                          f' FROM events {predicate} ORDER BY id LIMIT 500 FOR UPDATE'),
                                  {'last': last} if last is not None else {}).mappings().all()
        if not rows:
            break
        for row in rows:
            if decrypting:
                private = json.loads(decrypt(row['secure_detail'], field=FIELDS[0].name)) if row['secure_detail'] is not None else {}
                if not isinstance(private, dict) or private.keys() & row['detail'].keys():
                    raise ValueError('이력 상세의 키가 겹쳐요')
                detail = {**row['detail'], **private}
                connection.execute(sa.text('UPDATE events SET detail=CAST(:detail AS jsonb) WHERE id=:id'),
                                   {'id': row['id'], 'detail': json.dumps(detail, ensure_ascii=False, allow_nan=False)})
            else:
                public, private = split(row['detail'])
                connection.execute(sa.text('UPDATE events SET detail=CAST(:detail AS jsonb),secure_detail=:secure WHERE id=:id'),
                                   {'id': row['id'], 'detail': json.dumps(public, ensure_ascii=False, allow_nan=False),
                                    'secure': encrypt(json.dumps(private, ensure_ascii=False, allow_nan=False), field=FIELDS[0].name)})
        last = rows[-1]['id']


def upgrade():
    keyring()
    op.add_column('events', sa.Column('secure_detail', sa.Text(), nullable=True))
    convert(op.get_bind())
    op.create_check_constraint('events_secure_detail_pii_check', 'events', "secure_detail IS NULL OR secure_detail ~ '^enc:v1:[^:]+:.+$'")


def downgrade():
    keyring()
    op.drop_constraint('events_secure_detail_pii_check', 'events', type_='check')
    convert(op.get_bind(), decrypting=True)
    op.drop_column('events', 'secure_detail')
