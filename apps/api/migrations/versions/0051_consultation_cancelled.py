"""확정한 상담을 취소했다는 알림 종류를 더해요."""

from importlib import import_module

from alembic import op

previous = import_module("apps.api.migrations.versions.0029_class_meetups")
revision = "0051"
down_revision = "0050"
branch_labels = depends_on = None
PREVIOUS_KINDS = f"{previous.PREVIOUS_KINDS},{previous.NEW_KINDS},'bus_arriving','join_requested'"


def upgrade():
    previous.replace_check("notifications", "kind", f"{PREVIOUS_KINDS},'consultation_cancelled'")


def downgrade():
    op.execute("DELETE FROM notifications WHERE kind='consultation_cancelled'")
    previous.replace_check("notifications", "kind", PREVIOUS_KINDS)
