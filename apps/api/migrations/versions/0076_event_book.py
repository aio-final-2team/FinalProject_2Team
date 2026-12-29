"""원 일정 표에 AI가 자료에서 옮긴 확인 전 일정도 담고, 일정 읽기 배정을 받아요."""

from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = depends_on = None


def _dispatch(kinds):
    """0075와 같은 꼴이에요. 자료 한 판을 읽는 일만 반 없이 배정해요."""
    schedule = ",".join(f"'{kind}'" for kind in ("consultation", "consult_prep", "consult_summary", "event_check", *kinds))
    documents = ",".join(f"'{kind}'" for kind in kinds)
    op.execute(f"""
        ALTER TABLE agent_dispatch DROP CONSTRAINT agent_dispatch_route,
        ADD CONSTRAINT agent_dispatch_route CHECK (
            (role='photo' AND work_type='photo') OR
            (role='note' AND work_type IN ('daily_note','medication','pickup')) OR
            (role='schedule' AND work_type IN ({schedule})) OR
            (role='reply' AND work_type IN ('inquiry','complaint','correction'))),
        DROP CONSTRAINT dispatch_room_or_document,
        ADD CONSTRAINT dispatch_room_or_document CHECK (classroom_id IS NOT NULL OR
            (source_kind IN ({documents}) AND work_type IS NOT DISTINCT FROM source_kind))
    """)


def upgrade():
    _dispatch(("menu_read", "event_read", "doc_compare"))
    # 확인한 일정은 자료·날짜·이름마다 하나예요. 확인 전 줄은 같은 이름·날짜로 끝날만 다른 것이 있을 수 있어요.
    op.execute("""
        ALTER TABLE org_events
            ADD COLUMN status text NOT NULL DEFAULT 'confirmed'
                CHECK (status IN ('pending','confirmed','unread','replaced')),
            ADD COLUMN kind text NOT NULL DEFAULT 'event' CHECK (kind IN ('event','period')),
            ADD COLUMN occasion uuid NOT NULL DEFAULT gen_random_uuid(),
            ADD COLUMN evidence jsonb NOT NULL DEFAULT '{}',
            ALTER COLUMN confirmed_by DROP NOT NULL,
            ALTER COLUMN confirmed_at DROP NOT NULL,
            ADD CONSTRAINT org_events_confirmed CHECK (
                (status<>'confirmed' OR confirmed_by IS NOT NULL) AND (confirmed_by IS NULL)=(confirmed_at IS NULL)),
            DROP CONSTRAINT org_events_org_id_document_id_date_title_key;
        UPDATE org_events SET kind='period' WHERE closed;
        CREATE UNIQUE INDEX org_events_confirmed_once ON org_events(org_id,document_id,date,title) WHERE status='confirmed';
        CREATE INDEX org_events_occasion ON org_events(org_id,occasion);
        CREATE INDEX org_events_document ON org_events(document_id)
    """)


def downgrade():
    # 옛 코드는 status를 몰라서 남은 줄을 모두 확인한 일정으로 읽어요. 사람이 확인하지 않은 줄부터 지워요.
    op.execute("""
        DELETE FROM org_events WHERE status<>'confirmed';
        DELETE FROM agent_dispatch WHERE source_kind='event_read';
        DROP INDEX org_events_document;
        DROP INDEX org_events_occasion;
        DROP INDEX org_events_confirmed_once;
        ALTER TABLE org_events DROP CONSTRAINT org_events_confirmed,
            DROP COLUMN status, DROP COLUMN kind, DROP COLUMN occasion, DROP COLUMN evidence,
            ALTER COLUMN confirmed_by SET NOT NULL, ALTER COLUMN confirmed_at SET NOT NULL,
            ADD CONSTRAINT org_events_org_id_document_id_date_title_key UNIQUE (org_id,document_id,date,title)
    """)
    _dispatch(("menu_read", "doc_compare"))
