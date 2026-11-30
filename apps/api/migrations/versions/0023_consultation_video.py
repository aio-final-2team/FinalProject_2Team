"""상담 방식과 화상 방 이름·참여 이력을 더해요."""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

PREVIOUS_ACTIONS = """'created', 'classified', 'info_requested', 'assigned',
    'reassigned', 'drafted', 'checked', 'returned', 'approved', 'rejected', 'held', 'resumed',
    'escalated', 'instructed', 'sent', 'booked', 'completed', 'tool_called', 'tool_failed',
    'permission_denied', 'parent_confirmed', 'risk_reclassified', 'dismissed',
    'answered_from_saved', 'slot_hold_expired', 'daily_note_drafted', 'daily_note_edited',
    'daily_note_confirmed', 'daily_note_sent', 'agent_requeued', 'consultation_delay_reported',
    'consultation_reminded', 'feed_post_created', 'feed_post_deleted', 'feed_post_hidden', 'photo_scope_changed',
    'message_added', 'out_of_scope_answered', 'cancelled', 'care_updated',
    'daily_note_corrected', 'slot_conflict_reproposed', 'report_acknowledged', 'consent_agreed'"""


def upgrade():
    op.execute("""
        ALTER TABLE consultation_bookings
          ADD COLUMN mode text NOT NULL DEFAULT 'in_person' CHECK (mode IN ('in_person','video')),
          ADD COLUMN video_room text,
          ADD CONSTRAINT consultation_bookings_video_room_check CHECK (
            (mode='in_person' AND video_room IS NULL) OR (mode='video' AND length(video_room)>=32 AND video_room IS NOT NULL))
    """)
    op.execute("ALTER TABLE events DROP CONSTRAINT events_action_check")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT events_action_check CHECK (action IN ({PREVIOUS_ACTIONS},'consultation_mode_changed','consultation_joined'))")


def downgrade():
    op.execute("DELETE FROM events WHERE action IN ('consultation_mode_changed','consultation_joined')")
    op.execute("ALTER TABLE events DROP CONSTRAINT events_action_check")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT events_action_check CHECK (action IN ({PREVIOUS_ACTIONS}))")
    op.drop_column("consultation_bookings", "video_room")
    op.drop_column("consultation_bookings", "mode")
