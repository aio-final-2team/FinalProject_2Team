"""퇴소 시각과 원 기록 삭제 이력을 남겨요."""

from importlib import import_module

from alembic import op

previous = import_module("apps.api.migrations.versions.0033_note_activities")
revision = "0035"
down_revision = "0034"
branch_labels = depends_on = None
PREVIOUS_ACTIONS = f"{previous.PREVIOUS_ACTIONS},'{previous.NEW_ACTION}'"
NEW_ACTION = "child_records_purged"


def upgrade():
    op.execute("""CREATE TABLE purged_orgs (
        org_id uuid PRIMARY KEY, purged_at timestamptz NOT NULL DEFAULT now(), counts jsonb
    )""")
    op.execute("ALTER TABLE children ADD COLUMN withdrawn_at timestamptz")
    op.execute("""
        UPDATE children c SET withdrawn_at=w.first_at FROM (
            SELECT org_id,detail->>'child_id' AS child_id,min(created_at) AS first_at
            FROM events WHERE action='photo_scope_changed' AND detail->>'withdrawn'='true'
            GROUP BY org_id,detail->>'child_id'
        ) w WHERE c.org_id=w.org_id AND c.id::text=w.child_id
    """)
    # 원이 승인한 답은 출처 카드가 지워져도 남겨요.
    op.execute("ALTER TABLE saved_answers DROP CONSTRAINT IF EXISTS saved_answers_source_card_required")
    op.execute("ALTER TABLE saved_answers ALTER COLUMN source_card_id DROP NOT NULL")
    previous.replace_actions(f"{PREVIOUS_ACTIONS},'{NEW_ACTION}'")


def downgrade():
    op.drop_table("purged_orgs")
    # 출처를 이미 지운 답은 보존하고, 그때만 이후 쓰기에 0034의 규칙을 적용해요.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM saved_answers WHERE source_card_id IS NULL) THEN
                ALTER TABLE saved_answers ADD CONSTRAINT saved_answers_source_card_required
                    CHECK (source_card_id IS NOT NULL) NOT VALID;
            ELSE
                ALTER TABLE saved_answers ALTER COLUMN source_card_id SET NOT NULL;
            END IF;
        END $$
    """)
    op.execute(f"DELETE FROM events WHERE action='{NEW_ACTION}'")
    previous.replace_actions(PREVIOUS_ACTIONS)
    op.drop_column("children", "withdrawn_at")
