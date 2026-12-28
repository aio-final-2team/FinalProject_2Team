"""자료에 사람이 읽을 공통 제목(display_title)을 더해요. 파일 이름(title)은 글을 뽑을 때 확장자를 읽어서 그대로 둬요."""

from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = depends_on = None


def upgrade():
    # 이미 올린 자료는 NULL로 둬요. 파일 이름으로 채우면 학부모에게 파일 이름이 다시 보여요.
    op.execute("ALTER TABLE documents ADD COLUMN display_title text")


def downgrade():
    op.drop_column("documents", "display_title")
