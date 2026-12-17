"""발송본을 바꾸지 않고 교사의 정정 후보에 필요한 활동만 보관한다."""
from alembic import op

revision = "0044"
down_revision = "0038"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE daily_note_revisions (
            review_id uuid PRIMARY KEY REFERENCES agent_reviews(id) ON DELETE CASCADE,
            org_id uuid NOT NULL,
            note_id uuid NOT NULL,
            version integer NOT NULL CHECK (version > 0),
            activities text NOT NULL CHECK (btrim(activities) <> ''),
            FOREIGN KEY (note_id,org_id) REFERENCES daily_notes(id,org_id) ON DELETE CASCADE
        )
    """)


def downgrade():
    op.execute("LOCK TABLE daily_note_revisions IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().exec_driver_sql("SELECT 1 FROM daily_note_revisions LIMIT 1").first():
        raise RuntimeError("보관 중인 정정 후보가 있어 이전 판으로 되돌릴 수 없어요.")
    op.drop_table("daily_note_revisions")
