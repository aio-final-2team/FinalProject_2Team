"""자료끼리 엇갈린 곳과 사람이 고른 결과를 event_checks에 담고, 자료 맞춰 보기 배정을 받아요."""

from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = depends_on = None


def _dispatch(kinds):
    """원 전체 자료는 반이 없어요. 자료 한 판을 읽는 일만 반 없이 배정해요."""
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
    _dispatch(("menu_read", "doc_compare"))
    op.execute("""
        ALTER TABLE event_checks
            ALTER COLUMN classroom_id DROP NOT NULL,
            ADD COLUMN choice text CHECK (choice IN ('new','old','both')),
            ADD CONSTRAINT event_checks_job FOREIGN KEY (dispatch_id,org_id) REFERENCES agent_dispatch(id,org_id),
            ADD CONSTRAINT event_checks_choice CHECK (
                CASE WHEN classroom_id IS NULL THEN (choice IS NULL)=(resolved_at IS NULL) ELSE choice IS NULL END);
        CREATE UNIQUE INDEX event_checks_documents ON event_checks(org_id,event_key)
            WHERE classroom_id IS NULL AND resolved_at IS NULL
    """)


def downgrade():
    # 옛 코드는 반이 빈 줄을 몰라요. 아직 고르지 않은 자료는 옛 방식대로 세워서 두 날짜가 함께 쓰이지 않게 해요.
    op.execute("""
        UPDATE documents d SET status='conflict_pending' FROM event_checks c, jsonb_array_elements(c.facts) f
        WHERE c.classroom_id IS NULL AND c.resolved_at IS NULL AND f->>'side'='new'
          AND (d.org_id,d.id)=(c.org_id,(f->>'document_id')::uuid) AND d.status='active';
        DELETE FROM event_checks WHERE classroom_id IS NULL;
        DELETE FROM agent_dispatch WHERE source_kind='doc_compare';
        DROP INDEX event_checks_documents;
        ALTER TABLE event_checks DROP CONSTRAINT event_checks_choice, DROP CONSTRAINT event_checks_job,
            DROP COLUMN choice, ALTER COLUMN classroom_id SET NOT NULL
    """)
    _dispatch(("menu_read",))
