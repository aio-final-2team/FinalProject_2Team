"""감독 판단 사유의 길이와 해시만 요청과 함께 보관한다."""

from importlib import import_module

from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = depends_on = None
previous = import_module("apps.api.migrations.versions.0039_service_logs")
ACTIONS = previous.ACTIONS


def upgrade():
    # 기존 확신 값이 한 건이라도 있으면 삭제 전 트랜잭션을 중단한다.
    op.execute("ALTER TABLE requests ADD CONSTRAINT requests_confidence_empty CHECK (risk_confidence IS NULL)")
    op.execute("""
        ALTER TABLE requests DROP COLUMN risk_confidence,
            ADD COLUMN risk_reason jsonb CHECK (risk_reason IS NULL OR (
                risk_level = 'uncertain'
                AND jsonb_typeof(risk_reason->'chars') = 'number'
                AND (risk_reason->>'chars')::integer BETWEEN 1 AND 80
                AND length(risk_reason->>'sha') = 64
                AND translate(risk_reason->>'sha', '0123456789abcdef', '') = ''
                AND risk_reason = jsonb_build_object('chars', risk_reason->'chars', 'sha', risk_reason->>'sha')
            ) IS TRUE)
    """)


def downgrade():
    op.execute("""
        ALTER TABLE requests DROP COLUMN risk_reason,
            ADD COLUMN risk_confidence real CHECK (risk_confidence BETWEEN 0 AND 1)
    """)
