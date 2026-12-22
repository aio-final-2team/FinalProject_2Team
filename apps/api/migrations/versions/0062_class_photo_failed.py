"""미완료 반 사진을 실패 상태로 표시하고 알림을 기록해요."""

from importlib import import_module

from alembic import op

previous = import_module("apps.api.migrations.versions.0035_child_withdrawn_at")
accounts = import_module("apps.api.migrations.versions.0032_accounts_signup")
revision = "0062"
down_revision = "0044"
branch_labels = depends_on = None
NEW_ACTION = "class_photo_failed"
NEW_KIND = "class_photo_failed"
PREVIOUS_ACTIONS = f"{previous.PREVIOUS_ACTIONS},'{previous.NEW_ACTION}'"
PREVIOUS_KINDS = f"{accounts.PREVIOUS_KINDS},'join_requested'"


def replace_check(table, column, values):
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))")


def upgrade():
    replace_check("class_photos", "status", "'processing','blurry','ready','published','removed','failed'")
    replace_check("events", "action", f"{PREVIOUS_ACTIONS},'{NEW_ACTION}'")
    replace_check("notifications", "kind", f"{PREVIOUS_KINDS},'{NEW_KIND}'")


def downgrade():
    op.execute("DELETE FROM notifications WHERE kind='class_photo_failed'")
    op.execute("DELETE FROM events WHERE action='class_photo_failed'")
    op.execute("UPDATE class_photos SET status='processing' WHERE status='failed'")
    replace_check("notifications", "kind", PREVIOUS_KINDS)
    replace_check("events", "action", PREVIOUS_ACTIONS)
    replace_check("class_photos", "status", "'processing','blurry','ready','published','removed'")
