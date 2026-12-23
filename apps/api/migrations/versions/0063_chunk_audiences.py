"""안내문 조각 안의 문장마다 '누구에게 해당하나'를 AI 제안과 사람 확인으로 나눠 담는 표를 더해요(더하기만)."""

from alembic import op

revision = "0063"
down_revision = "0064"  # 0064(재발급 토큰) 다음이에요
branch_labels = depends_on = None


def upgrade():
    # 한 줄 = 조각 원문에서 그대로 옮긴 문장 + 대상. 대상을 안 적은 문장은 줄을 만들지 않는다(정해지지 않음).
    # 조각이 지워지면(자료 삭제·다시 적재) 줄도 같이 지워져서 새 판은 처음부터 다시 확인받는다.
    op.execute("""
        CREATE TABLE document_chunk_audiences (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            chunk_id        bigint NOT NULL,
            org_id          uuid NOT NULL,
            line_text       text NOT NULL CHECK (length(line_text) BETWEEN 1 AND 500),
            proposed        jsonb,
            proposed_reason text,
            proposed_at     timestamptz,
            confirmed       jsonb,
            confirmed_by    uuid REFERENCES users(id),
            confirmed_at    timestamptz,
            FOREIGN KEY (chunk_id, org_id) REFERENCES document_chunks(id, org_id) ON DELETE CASCADE,
            UNIQUE (chunk_id, line_text),
            CHECK ((confirmed IS NULL) = (confirmed_by IS NULL) AND (confirmed IS NULL) = (confirmed_at IS NULL)),
            CHECK (proposed IS NULL OR jsonb_typeof(proposed) = 'object'),
            CHECK (confirmed IS NULL OR jsonb_typeof(confirmed) = 'object'),
            CHECK (proposed IS NOT NULL OR confirmed IS NOT NULL)
        )
    """)


def downgrade():
    op.execute("DROP TABLE document_chunk_audiences")
