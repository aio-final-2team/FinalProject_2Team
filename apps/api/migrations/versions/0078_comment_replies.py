"""댓글에 답글과 좋아요를 더해요. 있던 댓글은 두 칸이 비어 있어 그대로 원댓글이에요."""
from alembic import op

revision = "0078"
down_revision = "0077"
branch_labels = depends_on = None


def upgrade():
    # parent_id는 언제나 맨 위 댓글이에요. 답글에 답하면 reply_to_id에 그 답글을 적어요.
    # 계정·원을 실제로 지워 댓글 행이 없어져도 남이 쓴 답글은 남겨요.
    op.execute("""ALTER TABLE feed_comments
        ADD COLUMN parent_id uuid REFERENCES feed_comments(id) ON DELETE SET NULL,
        ADD COLUMN reply_to_id uuid REFERENCES feed_comments(id) ON DELETE SET NULL""")
    op.execute("CREATE INDEX feed_comments_parent_idx ON feed_comments(parent_id) WHERE parent_id IS NOT NULL")
    op.execute("CREATE INDEX feed_comments_reply_to_idx ON feed_comments(reply_to_id) WHERE reply_to_id IS NOT NULL")
    op.execute("""CREATE TABLE feed_comment_likes (
        org_id uuid NOT NULL REFERENCES organizations(id),
        comment_id uuid NOT NULL REFERENCES feed_comments(id) ON DELETE CASCADE,
        user_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (comment_id,user_id),
        FOREIGN KEY (user_id,org_id) REFERENCES users(id,org_id) ON DELETE CASCADE)""")


def downgrade():
    op.drop_table("feed_comment_likes")
    op.execute("ALTER TABLE feed_comments DROP COLUMN reply_to_id, DROP COLUMN parent_id")
