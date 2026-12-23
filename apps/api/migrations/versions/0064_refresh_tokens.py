"""재발급 토큰을 한 번 쓰면 다음 토큰으로 바꾸는(회전) 기록 표를 더해요."""
from alembic import op

revision = "0064"
down_revision = "0051"  # 머지 직전에 0063으로 맞춰요(0062 → 0063 → 0064)
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE refresh_tokens (
        id text PRIMARY KEY,
        family_id uuid NOT NULL,
        user_id uuid REFERENCES users(id) ON DELETE CASCADE,
        account_id uuid REFERENCES accounts(id) ON DELETE CASCADE,
        org_id uuid REFERENCES organizations(id) ON DELETE CASCADE,
        expires_at timestamptz NOT NULL,
        used_at timestamptz,
        replaced_by text,
        revoked_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        CHECK (user_id IS NOT NULL OR account_id IS NOT NULL))""")
    op.execute("CREATE INDEX refresh_tokens_family_idx ON refresh_tokens(family_id)")
    op.execute("CREATE INDEX refresh_tokens_expires_idx ON refresh_tokens(expires_at)")
    op.execute("CREATE INDEX refresh_tokens_user_idx ON refresh_tokens(user_id)")
    op.execute("CREATE INDEX refresh_tokens_account_idx ON refresh_tokens(account_id)")


def downgrade():
    op.execute("DROP TABLE refresh_tokens")
