"""보호자의 원 칸 글에 동네 공개 설정을 더해요."""

from alembic import op

revision = "0025"
down_revision = "0024"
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
    'daily_note_corrected', 'slot_conflict_reproposed', 'report_acknowledged', 'consent_agreed', 'consultation_mode_changed', 'consultation_joined'"""
NEW_ACTIONS = "'neighborhood_shared', 'neighborhood_unshared'"
CONSENT_ITEMS = "'terms','privacy','ai_processing','child_info','child_health','child_face'"


def upgrade():
    op.execute("""ALTER TABLE feed_posts ADD COLUMN share_neighborhood boolean NOT NULL DEFAULT false,
        ADD CONSTRAINT feed_posts_neighborhood_check CHECK (NOT share_neighborhood OR lane='org')""")
    op.execute("""CREATE INDEX feed_posts_neighborhood_time_idx ON feed_posts (created_at DESC, id DESC)
        WHERE share_neighborhood AND status='published' AND deleted_at IS NULL""")
    op.execute("ALTER TABLE events DROP CONSTRAINT events_action_check")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT events_action_check CHECK (action IN ({PREVIOUS_ACTIONS}, {NEW_ACTIONS}))")
    # 동네 공개는 다른 원 학부모에게 사진까지 보이므로 가입 동의 항목으로 받아요.
    op.execute("ALTER TABLE user_consents DROP CONSTRAINT user_consents_item_check")
    op.execute(f"ALTER TABLE user_consents ADD CONSTRAINT user_consents_item_check CHECK (item IN ({CONSENT_ITEMS},'neighborhood_share'))")


def downgrade():
    op.execute("DELETE FROM user_consents WHERE item='neighborhood_share'")
    op.execute("ALTER TABLE user_consents DROP CONSTRAINT user_consents_item_check")
    op.execute(f"ALTER TABLE user_consents ADD CONSTRAINT user_consents_item_check CHECK (item IN ({CONSENT_ITEMS}))")
    op.execute(f"DELETE FROM events WHERE action IN ({NEW_ACTIONS})")
    op.execute("ALTER TABLE events DROP CONSTRAINT events_action_check")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT events_action_check CHECK (action IN ({PREVIOUS_ACTIONS}))")
    op.execute("ALTER TABLE feed_posts DROP COLUMN share_neighborhood")
