"""미완료 반 사진을 실패 상태로 표시하고 알림을 기록해요."""

from importlib import import_module

from alembic import op

screen = import_module("apps.api.migrations.versions.0050_consultation_screen")
cancel = import_module("apps.api.migrations.versions.0051_consultation_cancelled")
revision = "0062"
down_revision = "0063"  # 0063(안내문 대상) 다음이에요
branch_labels = depends_on = None
NEW_ACTIONS = "'class_photo_failed'"
ACTIONS = f"{screen.ACTIONS},{NEW_ACTIONS}"
NEW_KIND = "class_photo_failed"
PREVIOUS_KINDS = f"{cancel.PREVIOUS_KINDS},'consultation_cancelled'"


def replace_check(table, column, values):
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {table}_{column}_check")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {table}_{column}_check CHECK ({column} IN ({values}))")


def upgrade():
    replace_check("class_photos", "status", "'processing','blurry','ready','published','removed','failed'")
    replace_check("events", "action", ACTIONS)
    replace_check("notifications", "kind", f"{PREVIOUS_KINDS},'{NEW_KIND}'")


def downgrade():
    op.execute("DELETE FROM notifications WHERE kind='class_photo_failed'")
    op.execute("DELETE FROM events WHERE action='class_photo_failed'")
    op.execute("UPDATE class_photos SET status='processing' WHERE status='failed'")
    replace_check("notifications", "kind", PREVIOUS_KINDS)
    replace_check("events", "action", screen.ACTIONS)
    replace_check("class_photos", "status", "'processing','blurry','ready','published','removed'")
