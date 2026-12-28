"""선생님이 투약·귀가 완료를 되돌리면 요청한 보호자에게 가는 알림 종류를 더해요."""

from importlib import import_module

from alembic import op

photo_failed = import_module("apps.api.migrations.versions.0062_class_photo_failed")
more = import_module("apps.api.migrations.versions.0066_more_notifications")
revision = "0071"
down_revision = "0070"
branch_labels = depends_on = None
PREVIOUS_KINDS = f"{more.PREVIOUS_KINDS},{more.NEW_KINDS}"
NEW_KIND = "care_undone"


def upgrade():
    photo_failed.replace_check("notifications", "kind", f"{PREVIOUS_KINDS},'{NEW_KIND}'")


def downgrade():
    op.execute(f"DELETE FROM notifications WHERE kind='{NEW_KIND}'")
    photo_failed.replace_check("notifications", "kind", PREVIOUS_KINDS)
