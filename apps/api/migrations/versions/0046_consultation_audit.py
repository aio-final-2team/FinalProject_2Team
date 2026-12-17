"""상담 초안 시각과 행사 해결자를 보존하고 상담·알림 이벤트를 허용한다."""

from importlib import import_module

from alembic import op

revision = "0046"
down_revision = "0040"
branch_labels = depends_on = None

previous = import_module("apps.api.migrations.versions.0040_request_audit")
replace_actions = import_module("apps.api.migrations.versions.0033_note_activities").replace_actions
NEW_ACTIONS = "'consultation_note_uploaded','consultation_note_edited','consultation_note_confirmed','notification_deferred'"
ACTIONS = f"{previous.ACTIONS},{NEW_ACTIONS}"


def upgrade():
    op.execute("ALTER TABLE consultation_notes ADD COLUMN drafted_at timestamptz")
    op.execute("""
        ALTER TABLE event_checks ADD COLUMN resolved_by uuid,
          ADD FOREIGN KEY (resolved_by,org_id) REFERENCES users(id,org_id) ON DELETE SET NULL (resolved_by),
          ADD CHECK (resolved_by IS NULL OR resolved_at IS NOT NULL)
    """)
    replace_actions(ACTIONS)


def downgrade():
    op.execute(f"DELETE FROM events WHERE action IN ({NEW_ACTIONS})")
    replace_actions(previous.ACTIONS)
    op.drop_column("event_checks", "resolved_by")
    op.drop_column("consultation_notes", "drafted_at")
