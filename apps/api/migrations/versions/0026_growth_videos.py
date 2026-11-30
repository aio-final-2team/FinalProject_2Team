"""보호자가 만든 성장 영상 작업과 파일 위치를 보관해요."""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE growth_videos (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        org_id uuid NOT NULL REFERENCES organizations(id),
        child_id uuid NOT NULL,
        requester_id uuid NOT NULL,
        status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed','expired')),
        photo_ids uuid[] NOT NULL CHECK (cardinality(photo_ids) BETWEEN 3 AND 12),
        storage_path text,
        size_bytes bigint CHECK (size_bytes > 0),
        created_at timestamptz NOT NULL DEFAULT now(),
        error text,
        FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
        FOREIGN KEY (requester_id,org_id) REFERENCES users(id,org_id)
    )""")
    op.execute("CREATE UNIQUE INDEX growth_videos_active_idx ON growth_videos(child_id) WHERE status IN ('queued','running')")


def downgrade():
    op.execute("DROP TABLE growth_videos")
