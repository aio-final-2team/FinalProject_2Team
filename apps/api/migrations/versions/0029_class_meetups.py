"""반 모임·참석 답변과 반별 하원 시각을 저장해요."""

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = depends_on = None

PREVIOUS_ACTIONS = """'created', 'classified', 'info_requested', 'assigned',
    'reassigned', 'drafted', 'checked', 'returned', 'approved', 'rejected', 'held', 'resumed',
    'escalated', 'instructed', 'sent', 'booked', 'completed', 'tool_called', 'tool_failed',
    'permission_denied', 'parent_confirmed', 'risk_reclassified', 'dismissed',
    'answered_from_saved', 'slot_hold_expired', 'daily_note_drafted', 'daily_note_edited',
    'daily_note_confirmed', 'daily_note_sent', 'agent_requeued', 'consultation_delay_reported',
    'consultation_reminded', 'feed_post_created', 'feed_post_deleted', 'feed_post_hidden', 'photo_scope_changed',
    'message_added', 'out_of_scope_answered', 'cancelled', 'care_updated',
    'daily_note_corrected', 'slot_conflict_reproposed', 'report_acknowledged', 'consent_agreed', 'consultation_mode_changed', 'consultation_joined', 'neighborhood_shared', 'neighborhood_unshared', 'feed_liked', 'feed_unliked', 'feed_comment_created', 'feed_comment_deleted', 'class_photo_uploaded', 'class_photo_face_decided', 'class_photo_published', 'feed_face_decided'"""
PREVIOUS_KINDS = """'needs_info', 'new_card', 'urgent_complaint', 'uncertain_complaint', 'director_report',
    'on_hold', 'sent_or_booked', 'parent_confirmed', 'completed', 'rejected', 'note_sent', 'slot_hold_expired',
    'hold_resumed', 'consultation_ending', 'consultation_delayed', 'care_requested', 'care_confirmed',
    'parent_message', 'reassigned', 'consultation_booked', 'note_corrected', 'cancelled', 'care_rejected', 'memory_candidate', 'feed_comment', 'photo_face_candidate'"""
NEW_ACTIONS = "'class_meetup_created','class_meetup_rsvped','class_meetup_fixed','class_meetup_cancelled'"
NEW_KINDS = "'class_meetup_fixed','class_meetup_cancelled'"
DDL = """
ALTER TABLE classrooms ADD COLUMN dismissal_times time[] NOT NULL DEFAULT '{}';
CREATE TABLE class_meetups (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    classroom_id uuid NOT NULL,
    organizer_id uuid NOT NULL,
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 100 AND btrim(title) <> ''),
    place text NOT NULL CHECK (char_length(place) BETWEEN 1 AND 300 AND btrim(place) <> ''),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','fixed','cancelled')),
    fixed_slot_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (status <> 'fixed' OR fixed_slot_id IS NOT NULL),
    FOREIGN KEY (classroom_id,org_id) REFERENCES classrooms(id,org_id),
    FOREIGN KEY (organizer_id,org_id) REFERENCES users(id,org_id),
    UNIQUE (id,org_id)
);
CREATE INDEX class_meetups_class_time_idx ON class_meetups(org_id,classroom_id,created_at DESC,id DESC);
CREATE TABLE class_meetup_slots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    meetup_id uuid NOT NULL,
    start_at timestamptz NOT NULL,
    end_at timestamptz NOT NULL,
    CHECK (end_at-start_at BETWEEN interval '30 minutes' AND interval '180 minutes'),
    FOREIGN KEY (meetup_id,org_id) REFERENCES class_meetups(id,org_id),
    UNIQUE (id,meetup_id,org_id)
);
ALTER TABLE class_meetups ADD CONSTRAINT class_meetups_fixed_slot_fkey
    FOREIGN KEY (fixed_slot_id,id,org_id) REFERENCES class_meetup_slots(id,meetup_id,org_id);
CREATE TABLE class_meetup_rsvps (
    org_id uuid NOT NULL,
    meetup_id uuid NOT NULL,
    guardian_id uuid NOT NULL,
    attendance text NOT NULL CHECK (attendance IN ('yes','no')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (meetup_id,guardian_id),
    FOREIGN KEY (meetup_id,org_id) REFERENCES class_meetups(id,org_id),
    FOREIGN KEY (guardian_id,org_id) REFERENCES users(id,org_id)
);
"""


def replace_check(table, column, values):
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))")


def upgrade():
    op.execute(DDL)
    replace_check("events", "action", f"{PREVIOUS_ACTIONS},{NEW_ACTIONS}")
    replace_check("notifications", "kind", f"{PREVIOUS_KINDS},{NEW_KINDS}")


def downgrade():
    op.execute(f"DELETE FROM notifications WHERE kind IN ({NEW_KINDS})")
    op.execute(f"DELETE FROM events WHERE action IN ({NEW_ACTIONS})")
    replace_check("notifications", "kind", PREVIOUS_KINDS)
    replace_check("events", "action", PREVIOUS_ACTIONS)
    op.execute("ALTER TABLE class_meetups DROP CONSTRAINT class_meetups_fixed_slot_fkey")
    op.drop_table("class_meetup_rsvps")
    op.drop_table("class_meetup_slots")
    op.drop_table("class_meetups")
    op.drop_column("classrooms", "dismissal_times")
