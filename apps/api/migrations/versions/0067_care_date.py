"""투약·하원 요청에 '어느 날 일인지'(care_date)를 더해요. 옛 요청은 만든 날(한국 시각)로 채워요."""

from alembic import op

revision = "0067"
down_revision = "0066"  # 0066(앱 안 알림 네 종류) 다음이에요
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE requests ADD COLUMN care_date date")
    op.execute("""
        UPDATE requests SET care_date=(created_at AT TIME ZONE 'Asia/Seoul')::date
        WHERE type IN ('medication','pickup')
    """)
    op.execute("CREATE INDEX requests_care_date ON requests (org_id,classroom_id,care_date) WHERE care_date IS NOT NULL")


def downgrade():
    op.execute("DROP INDEX IF EXISTS requests_care_date")
    op.execute("ALTER TABLE requests DROP COLUMN care_date")
