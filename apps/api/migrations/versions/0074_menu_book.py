"""교직원 자료 한 판당 식단 읽기 한 건과 근거가 있는 끼니를 저장해요."""

from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = depends_on = None


def _route(schedule):
    op.execute(f"""
        ALTER TABLE agent_dispatch DROP CONSTRAINT agent_dispatch_route,
        ADD CONSTRAINT agent_dispatch_route CHECK (
            (role='photo' AND work_type='photo') OR
            (role='note' AND work_type IN ('daily_note','medication','pickup')) OR
            (role='schedule' AND work_type IN ('consultation','consult_prep','consult_summary','event_check'{schedule})) OR
            (role='reply' AND work_type IN ('inquiry','complaint','correction')))
    """)


def upgrade():
    _route(",'menu_read'")
    # 반이 생기기 전에 올린 원 전체 자료도 딱 한 번 읽어요. 권한은 자료의 원·반을 따라요.
    op.execute("""
        ALTER TABLE agent_dispatch ALTER COLUMN classroom_id DROP NOT NULL,
            ADD CONSTRAINT dispatch_room_or_document CHECK (classroom_id IS NOT NULL OR
              (source_kind='menu_read' AND work_type IS NOT DISTINCT FROM 'menu_read'));
        CREATE TABLE menu_book (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id uuid NOT NULL,
            document_id uuid NOT NULL,
            day date,
            meal text NOT NULL,
            dishes jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(dishes)='array'),
            legend jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(legend)='object'),
            evidence jsonb NOT NULL DEFAULT '{}',
            status text NOT NULL CHECK (status IN ('pending','confirmed','unread','conflict','empty','replaced')),
            confirmed_by uuid,
            confirmed_at timestamptz,
            CHECK ((confirmed_by IS NULL) = (confirmed_at IS NULL)),
            CHECK (status <> 'confirmed' OR confirmed_by IS NOT NULL),
            CHECK ((day IS NULL) = (meal = '')),
            FOREIGN KEY (document_id,org_id) REFERENCES documents(id,org_id) ON DELETE CASCADE,
            FOREIGN KEY (confirmed_by,org_id) REFERENCES users(id,org_id),
            UNIQUE NULLS NOT DISTINCT (org_id,document_id,day,meal)
        );
        CREATE INDEX menu_book_day ON menu_book(org_id,day);
        CREATE TABLE menu_item_links (
            item text PRIMARY KEY,
            names jsonb NOT NULL CHECK (jsonb_typeof(names)='array'),
            beyond boolean NOT NULL
        );
        CREATE TABLE menu_name_reads (
            item text NOT NULL,
            dish text NOT NULL,
            marks text NOT NULL,
            doubt boolean NOT NULL,
            PRIMARY KEY (item,dish,marks)
        );
        CREATE TABLE menu_answers (
            org_id uuid NOT NULL,
            document_id uuid NOT NULL,
            item text NOT NULL,
            suggested jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(suggested)='array'),
            foods jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(foods)='object'),
            answered_by uuid,
            answered_at timestamptz,
            CHECK ((answered_by IS NULL) = (answered_at IS NULL)),
            PRIMARY KEY (org_id,document_id,item),
            FOREIGN KEY (document_id,org_id) REFERENCES documents(id,org_id) ON DELETE CASCADE,
            FOREIGN KEY (answered_by,org_id) REFERENCES users(id,org_id)
        )
    """)


def downgrade():
    op.execute("DROP TABLE menu_answers, menu_name_reads, menu_item_links, menu_book")
    op.execute("DELETE FROM agent_dispatch WHERE source_kind='menu_read'")
    op.execute("""ALTER TABLE agent_dispatch DROP CONSTRAINT dispatch_room_or_document,
                  ALTER COLUMN classroom_id SET NOT NULL""")
    _route("")
