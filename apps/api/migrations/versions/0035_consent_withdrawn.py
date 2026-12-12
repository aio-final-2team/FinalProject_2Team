"""선택 동의(동네 공개)를 끈 이력을 남길 수 있게 해요."""

from importlib import import_module

from alembic import op

previous = import_module("apps.api.migrations.versions.0033_note_activities")
revision = "0035"
down_revision = "0034"
branch_labels = depends_on = None
PREVIOUS_ACTIONS = f"{previous.PREVIOUS_ACTIONS},'{previous.NEW_ACTION}'"
NEW_ACTION = "consent_withdrawn"


def upgrade():
    previous.replace_actions(f"{PREVIOUS_ACTIONS},'{NEW_ACTION}'")


def downgrade():
    op.execute(f"DELETE FROM events WHERE action='{NEW_ACTION}'")
    previous.replace_actions(PREVIOUS_ACTIONS)
