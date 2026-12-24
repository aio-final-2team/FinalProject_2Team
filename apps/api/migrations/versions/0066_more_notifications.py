"""앱 안 알림 네 종류(상담 시작 10분 전·사진 도착·보호자 연결 승인·원장 대신 처리)와 아이를 가리키는 알림 대상을 더해요."""

from importlib import import_module

from alembic import op

photo_failed = import_module("apps.api.migrations.versions.0062_class_photo_failed")
revision = "0066"
down_revision = "0065"  # 0065(휴대폰 알림 기기) 다음이에요
branch_labels = depends_on = None
PREVIOUS_KINDS = f"{photo_failed.PREVIOUS_KINDS},'{photo_failed.NEW_KIND}'"
NEW_KINDS = "'consultation_starting','class_photo_published','join_approved','care_handled'"
PREVIOUS_SUBJECTS = "'daily_note','feed_post','feed_photo'"


def upgrade():
    photo_failed.replace_check("notifications", "kind", f"{PREVIOUS_KINDS},{NEW_KINDS}")
    photo_failed.replace_check("notifications", "subject_type", f"{PREVIOUS_SUBJECTS},'child'")


def downgrade():
    op.execute(f"DELETE FROM notifications WHERE kind IN ({NEW_KINDS}) OR subject_type='child'")
    photo_failed.replace_check("notifications", "subject_type", PREVIOUS_SUBJECTS)
    photo_failed.replace_check("notifications", "kind", PREVIOUS_KINDS)
