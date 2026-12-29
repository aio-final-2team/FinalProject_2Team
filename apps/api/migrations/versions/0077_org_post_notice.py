"""올린 사람이 고른 원 소식 알림 종류를 더해요."""
from importlib import import_module
from alembic import op

previous = import_module("apps.api.migrations.versions.0071_care_undone_notice")
checks = previous.photo_failed
revision = "0077"
down_revision = "0076"
branch_labels = depends_on = None
PREVIOUS_KINDS = f"{previous.PREVIOUS_KINDS},'{previous.NEW_KIND}'"


def upgrade():
    checks.replace_check("notifications", "kind", f"{PREVIOUS_KINDS},'org_post'")


def downgrade():
    op.execute("DELETE FROM notifications WHERE kind='org_post'")
    checks.replace_check("notifications", "kind", PREVIOUS_KINDS)
