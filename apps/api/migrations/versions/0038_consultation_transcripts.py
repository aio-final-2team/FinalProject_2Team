"""예약 없는 대본 초안은 원래 담임 배정과 수명을 같이한다."""

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = depends_on = None

# 0024의 예약 녹취 제약은 업그레이드와 복구 양쪽에서 유지한다.
BOOKED = """
    (status IN ('pending','processing') AND audio_path IS NOT NULL AND content IS NULL AND ai_original IS NULL)
    OR (status='failed' AND audio_path IS NOT NULL AND failure_reason IS NOT NULL AND content IS NULL)
    OR (status='draft' AND audio_path IS NOT NULL AND content IS NOT NULL AND ai_original IS NOT NULL AND jsonb_typeof(content)='object' AND jsonb_typeof(ai_original)='object')
    OR (status='confirmed' AND content IS NOT NULL AND ai_original IS NOT NULL AND jsonb_typeof(content)='object' AND jsonb_typeof(ai_original)='object'
        AND confirmed_at IS NOT NULL AND confirmed_by IS NOT NULL)
"""


def upgrade():
    op.execute(f"""
        ALTER TABLE consultation_notes ALTER COLUMN booking_id DROP NOT NULL,
            ADD COLUMN dispatch_id uuid UNIQUE,
            ADD FOREIGN KEY (dispatch_id,org_id) REFERENCES agent_dispatch(id,org_id) ON DELETE CASCADE,
            DROP CONSTRAINT consultation_notes_state_check,
            ADD CONSTRAINT consultation_notes_state_check CHECK (
                (booking_id IS NOT NULL AND dispatch_id IS NULL AND ({BOOKED}))
                OR (booking_id IS NULL AND dispatch_id IS NOT NULL AND audio_path IS NULL AND status='draft'
                    AND confirmed_at IS NULL AND confirmed_by IS NULL AND content IS NOT NULL
                    AND jsonb_typeof(content)='object' AND ai_original IS NOT NULL
                    AND ai_original->'content' IS NOT DISTINCT FROM content
                    AND coalesce(btrim(ai_original->>'transcript'),'') <> ''))
    """)


def downgrade():
    # 대본 초안이 남아 있으면 NOT NULL 복구가 실패하며 트랜잭션 전체가 되돌아간다.
    op.execute(f"""
        ALTER TABLE consultation_notes ALTER COLUMN booking_id SET NOT NULL,
            DROP CONSTRAINT consultation_notes_state_check, DROP COLUMN dispatch_id,
            ADD CONSTRAINT consultation_notes_state_check CHECK ({BOOKED})
    """)
