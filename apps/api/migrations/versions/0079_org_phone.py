"""원장이 적은 원 대표 전화번호 칸을 더해요. 비어 있어도 되는 칸 하나라 무중단이에요."""
from alembic import op

revision = "0079"
down_revision = "0078"  # 0078(원 소식 댓글)이 먼저 들어가면 0078로 바꿔요
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE organizations ADD COLUMN phone text")


def downgrade():
    op.execute("ALTER TABLE organizations DROP COLUMN phone")
