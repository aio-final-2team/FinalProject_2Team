"""선생님·원장이 확인한 원 일정 표를 더해요. 학부모 원 일정과 원 쉬는 날은 이 표만 읽어요. 표 추가만이라 무중단이에요."""
from alembic import op

revision = "0070"
down_revision = "0067"  # 0067(투약·하원 날짜) 다음이에요. 0068·0069가 먼저 들어가면 마지막 번호로 이어요
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE org_events (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
        document_id uuid NOT NULL,
        title text NOT NULL CHECK (btrim(title) <> '' AND char_length(title) <= 100),
        date date NOT NULL,
        end_date date CHECK (end_date IS NULL OR end_date >= date),
        closed boolean NOT NULL DEFAULT false,
        confirmed_by uuid NOT NULL,
        confirmed_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (org_id, document_id, date, title),
        FOREIGN KEY (document_id, org_id) REFERENCES documents(id, org_id) ON DELETE CASCADE,
        FOREIGN KEY (confirmed_by, org_id) REFERENCES users(id, org_id))""")
    op.execute("CREATE INDEX org_events_day_idx ON org_events(org_id, date)")


def downgrade():
    op.execute("DROP TABLE org_events")
