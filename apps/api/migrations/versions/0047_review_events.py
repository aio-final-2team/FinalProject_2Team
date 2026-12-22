"""배정 회수와 검토 재초안을 업무 이력에 허용해요."""

from importlib import import_module

from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = depends_on = None
prior = import_module("apps.api.migrations.versions.0046_consultation_audit")
actions = import_module("apps.api.migrations.versions.0033_note_activities")
PREVIOUS_ACTIONS = prior.ACTIONS
NEW_ACTIONS = "'dispatch_recovered','review_redrafted'"
ACTIONS = f"{PREVIOUS_ACTIONS},{NEW_ACTIONS}"


def upgrade():
    actions.replace_actions(ACTIONS)


def downgrade():
    # 옛 판에서도 사건의 주체·시각·상세는 남도록 옛 action으로 바꿔 보존한다.
    op.execute(f"UPDATE events SET action='checked' WHERE action IN ({NEW_ACTIONS})")
    actions.replace_actions(PREVIOUS_ACTIONS)
