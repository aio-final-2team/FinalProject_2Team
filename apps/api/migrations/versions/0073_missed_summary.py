"""반 글의 분량에 맞게 요약한 문장 목록을 저장해요."""

from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = depends_on = None


def _summary_check(length):
    op.execute(f"""
        ALTER TABLE class_missed_reads
        DROP CONSTRAINT class_missed_reads_summary_check,
        ADD CONSTRAINT class_missed_reads_summary_check
        CHECK (jsonb_typeof(summary) = 'array' AND jsonb_array_length(summary) {length})
    """)


def upgrade():
    _summary_check("> 0")


def downgrade():
    # 요약은 다시 만들 수 있어요. 읽음 시각과 세 줄짜리 캐시는 보존해요.
    op.execute("UPDATE class_missed_reads SET cache_key='',summary=NULL WHERE jsonb_array_length(summary) <> 3")
    _summary_check("= 3")
