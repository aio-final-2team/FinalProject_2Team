"""상담 초안 시각과 행사 해결자를 보존하고 상담·알림 이벤트를 허용한다."""

from importlib import import_module

from alembic import op

revision = "0043"
down_revision = "0039"
branch_labels = depends_on = None

# 0039까지 마지막으로 events_action_check를 바꾼 판이다.
previous = import_module("apps.api.migrations.versions.0035_child_withdrawn_at")
replace_actions = import_module("apps.api.migrations.versions.0033_note_activities").replace_actions
PREVIOUS_ACTIONS = f"{previous.PREVIOUS_ACTIONS},'{previous.NEW_ACTION}'"
NEW_ACTIONS = "'consultation_note_uploaded','consultation_note_edited','consultation_note_confirmed','notification_deferred'"


def upgrade():
    op.execute("ALTER TABLE consultation_notes ADD COLUMN drafted_at timestamptz")
    op.execute("""
        ALTER TABLE event_checks ADD COLUMN resolved_by uuid,
          ADD FOREIGN KEY (resolved_by,org_id) REFERENCES users(id,org_id) ON DELETE SET NULL (resolved_by),
          ADD CHECK (resolved_by IS NULL OR resolved_at IS NOT NULL)
    """)
    replace_actions(f"{PREVIOUS_ACTIONS},{NEW_ACTIONS}")


def downgrade():
    op.execute(f"DELETE FROM events WHERE action IN ({NEW_ACTIONS})")
    replace_actions(PREVIOUS_ACTIONS)
    op.drop_column("event_checks", "resolved_by")
    op.drop_column("consultation_notes", "drafted_at")
