"""글을 읽을 수 있는 사람의 좋아요·댓글과 글쓴이 알림을 보관해요."""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = depends_on = None

PREVIOUS_ACTIONS = """'created', 'classified', 'info_requested', 'assigned',
    'reassigned', 'drafted', 'checked', 'returned', 'approved', 'rejected', 'held', 'resumed',
    'escalated', 'instructed', 'sent', 'booked', 'completed', 'tool_called', 'tool_failed',
    'permission_denied', 'parent_confirmed', 'risk_reclassified', 'dismissed',
    'answered_from_saved', 'slot_hold_expired', 'daily_note_drafted', 'daily_note_edited',
    'daily_note_confirmed', 'daily_note_sent', 'agent_requeued', 'consultation_delay_reported',
    'consultation_reminded', 'feed_post_created', 'feed_post_deleted', 'feed_post_hidden', 'photo_scope_changed',
    'message_added', 'out_of_scope_answered', 'cancelled', 'care_updated',
    'daily_note_corrected', 'slot_conflict_reproposed', 'report_acknowledged', 'consent_agreed', 'consultation_mode_changed', 'consultation_joined', 'neighborhood_shared', 'neighborhood_unshared'"""
PREVIOUS_KINDS = """'needs_info', 'new_card', 'urgent_complaint', 'uncertain_complaint',
    'director_report', 'on_hold', 'sent_or_booked', 'parent_confirmed', 'completed', 'rejected',
    'note_sent', 'slot_hold_expired', 'hold_resumed', 'consultation_ending', 'consultation_delayed',
    'care_requested', 'care_confirmed', 'parent_message', 'reassigned', 'consultation_booked', 'note_corrected',
    'cancelled', 'care_rejected', 'memory_candidate'"""
TABLES = """CREATE TABLE feed_likes (
    org_id uuid NOT NULL REFERENCES organizations(id),
    post_id uuid NOT NULL REFERENCES feed_posts(id) ON DELETE CASCADE,
    user_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (post_id,user_id),
    FOREIGN KEY (user_id,org_id) REFERENCES users(id,org_id) ON DELETE CASCADE
);
CREATE TABLE feed_comments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    post_id uuid NOT NULL REFERENCES feed_posts(id) ON DELETE CASCADE,
    author_id uuid NOT NULL,
    body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 1000 AND btrim(body) <> ''),
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    FOREIGN KEY (author_id,org_id) REFERENCES users(id,org_id) ON DELETE CASCADE
);
CREATE INDEX feed_comments_post_time_idx ON feed_comments(post_id,created_at,id) WHERE deleted_at IS NULL;"""
NEW_ACTIONS = "'feed_liked', 'feed_unliked', 'feed_comment_created', 'feed_comment_deleted'"


def checks(actions, kinds, subjects):
    for table, column, values in (("events", "action", actions), ("notifications", "kind", kinds),
                                  ("notifications", "subject_type", subjects)):
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))")


def upgrade():
    op.execute(TABLES)
    checks(f"{PREVIOUS_ACTIONS}, {NEW_ACTIONS}", f"{PREVIOUS_KINDS}, 'feed_comment'", "'daily_note', 'feed_post'")


def downgrade():
    op.execute("DELETE FROM notifications WHERE kind='feed_comment' OR subject_type='feed_post'")
    op.execute(f"DELETE FROM events WHERE action IN ({NEW_ACTIONS})")
    checks(PREVIOUS_ACTIONS, PREVIOUS_KINDS, "'daily_note'")
    op.drop_table("feed_comments")
    op.drop_table("feed_likes")
