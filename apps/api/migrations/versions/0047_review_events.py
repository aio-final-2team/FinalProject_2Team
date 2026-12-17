"""배정 회수와 검토 재초안을 업무 이력에 허용해요."""

from importlib import import_module

from alembic import op

revision = "0047"
down_revision = "0039"
branch_labels = depends_on = None
prior = import_module("apps.api.migrations.versions.0039_service_logs")
fallback = import_module("apps.api.migrations.versions.0035_child_withdrawn_at")
actions = import_module("apps.api.migrations.versions.0033_note_activities")
PREVIOUS_ACTIONS = getattr(prior, "ACTIONS", f"{fallback.PREVIOUS_ACTIONS},'{fallback.NEW_ACTION}'")
NEW_ACTIONS = "'dispatch_recovered','review_redrafted'"
ACTIONS = f"{PREVIOUS_ACTIONS},{NEW_ACTIONS}"


def upgrade():
    actions.replace_actions(ACTIONS)


def downgrade():
    op.execute(f"DELETE FROM events WHERE action IN ({NEW_ACTIONS})")
    actions.replace_actions(PREVIOUS_ACTIONS)
