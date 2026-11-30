"""반 보호자마다 마지막 읽음 시각과 못 본 글 요약을 보관해요."""

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = depends_on = None

DDL = """
CREATE TABLE class_missed_reads (
    org_id uuid NOT NULL,
    classroom_id uuid NOT NULL,
    guardian_id uuid NOT NULL,
    read_at timestamptz,
    cache_key text NOT NULL DEFAULT '',
    summary jsonb CHECK (jsonb_typeof(summary) = 'array' AND jsonb_array_length(summary) = 3),
    PRIMARY KEY (classroom_id,guardian_id),
    FOREIGN KEY (classroom_id,org_id) REFERENCES classrooms(id,org_id),
    FOREIGN KEY (guardian_id,org_id) REFERENCES users(id,org_id)
);
"""


def upgrade():
    op.execute(DDL)


def downgrade():
    op.drop_table("class_missed_reads")
