"""알림장 활동 묶음과 사진 기반 활동 제안 이력을 저장해요."""

from importlib import import_module

from alembic import op

previous = import_module("apps.api.migrations.versions.0032_accounts_signup")
revision = "0033"
down_revision = "0032"
branch_labels = depends_on = None
PREVIOUS_ACTIONS = f"{previous.PREVIOUS_ACTIONS},{previous.NEW_ACTIONS}"
NEW_ACTION = "note_activities_suggested"


def replace_actions(values):
    op.execute("ALTER TABLE events DROP CONSTRAINT events_action_check")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT events_action_check CHECK (action IN ({values}))")


def upgrade():
    op.execute("""
        ALTER TABLE daily_note_inputs
        ADD COLUMN activity_items jsonb NOT NULL DEFAULT '[]'::jsonb
            CONSTRAINT daily_note_inputs_activity_items_array
            CHECK (jsonb_typeof(activity_items) = 'array')
    """)
    replace_actions(f"{PREVIOUS_ACTIONS},'{NEW_ACTION}'")


def downgrade():
    op.execute(f"DELETE FROM events WHERE action='{NEW_ACTION}'")
    replace_actions(PREVIOUS_ACTIONS)
    op.drop_column("daily_note_inputs", "activity_items")
