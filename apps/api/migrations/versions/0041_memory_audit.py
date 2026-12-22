"""기억 폐기와 승인 답 참고·수정량을 정식 사건으로 남겨요."""
from importlib import import_module

from alembic import op

revision = '0041'
down_revision = '0040'
branch_labels = depends_on = None
previous = import_module('apps.api.migrations.versions.0040_request_audit')
replace_actions = import_module('apps.api.migrations.versions.0033_note_activities').replace_actions
NEW_ACTIONS = "'memory_deleted','saved_answer_selected','saved_answer_approved'"
ACTIONS = f'{previous.ACTIONS},{NEW_ACTIONS}'


def upgrade():
    replace_actions(ACTIONS)


def downgrade():
    # 옛 판에서도 사건의 주체·시각·상세는 남도록 옛 action으로 바꿔 보존한다.
    op.execute(f"UPDATE events SET action='checked' WHERE action IN ({NEW_ACTIONS})")
    replace_actions(previous.ACTIONS)
