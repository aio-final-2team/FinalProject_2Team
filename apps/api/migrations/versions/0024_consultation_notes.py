"""가상 상담 음성의 담임 전용 기록 초안을 저장해요."""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
ALTER TABLE consultation_bookings ADD CONSTRAINT consultation_bookings_id_org_key UNIQUE (id, org_id);
CREATE TABLE consultation_notes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    booking_id uuid NOT NULL UNIQUE,
    created_by uuid NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','processing','draft','confirmed','failed')),
    audio_path text,
    ai_original jsonb,
    content jsonb,
    failure_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    confirmed_at timestamptz,
    confirmed_by uuid,
    FOREIGN KEY (booking_id,org_id) REFERENCES consultation_bookings(id,org_id),
    FOREIGN KEY (created_by,org_id) REFERENCES users(id,org_id),
    FOREIGN KEY (confirmed_by,org_id) REFERENCES users(id,org_id),
    CONSTRAINT consultation_notes_state_check CHECK (
        (status IN ('pending','processing') AND audio_path IS NOT NULL AND content IS NULL AND ai_original IS NULL)
        OR (status='failed' AND audio_path IS NOT NULL AND failure_reason IS NOT NULL AND content IS NULL)
        OR (status='draft' AND audio_path IS NOT NULL AND content IS NOT NULL AND ai_original IS NOT NULL AND jsonb_typeof(content)='object' AND jsonb_typeof(ai_original)='object')
        OR (status='confirmed' AND content IS NOT NULL AND ai_original IS NOT NULL AND jsonb_typeof(content)='object' AND jsonb_typeof(ai_original)='object'
            AND confirmed_at IS NOT NULL AND confirmed_by IS NOT NULL)
    )
);
    """)


def downgrade():
    op.drop_table("consultation_notes")
    op.drop_constraint("consultation_bookings_id_org_key", "consultation_bookings")
