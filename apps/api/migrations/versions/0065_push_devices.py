"""휴대폰 알림(FCM)을 받을 기기 토큰 표와, 알림을 폰으로 보냈는지 남기는 칸을 더해요. 표·칸 추가만이라 무중단이에요."""
from alembic import op

revision = "0065"
down_revision = "0062"  # 0062(반 사진 실패) 다음이에요
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE push_devices (
        token text PRIMARY KEY CHECK (char_length(token) BETWEEN 1 AND 4096),
        org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
        user_id uuid NOT NULL,
        platform text NOT NULL CHECK (platform IN ('android')),
        created_at timestamptz NOT NULL DEFAULT now(),
        last_seen_at timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (user_id, org_id) REFERENCES users(id, org_id) ON DELETE CASCADE)""")
    op.execute("CREATE INDEX push_devices_user_idx ON push_devices(user_id, org_id)")
    op.execute("ALTER TABLE notifications ADD COLUMN pushed_at timestamptz")


def downgrade():
    op.execute("ALTER TABLE notifications DROP COLUMN pushed_at")
    op.execute("DROP TABLE push_devices")
