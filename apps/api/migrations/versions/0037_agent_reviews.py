"""배정별 검토 카드와 반별 행사 날짜 점검을 저장한다."""

from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
ALTER TABLE consultation_notes ADD CONSTRAINT consultation_notes_id_org_key UNIQUE (id, org_id);
CREATE TABLE agent_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    dispatch_id uuid NOT NULL,
    incident_id uuid NOT NULL,
    input_version bigint NOT NULL,
    seq integer NOT NULL,
    classroom_id uuid NOT NULL,
    child_id uuid,
    role text NOT NULL,
    assignee_id uuid,
    kind text NOT NULL CHECK (kind IN ('needs_info','daily_note','consult_slots','director_report',
                                      'consult_summary','reply_draft')),
    purpose text NOT NULL CHECK (btrim(purpose) <> ''),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('unassigned','pending','in_review','on_hold','approved','rejected','done')),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    payload jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(payload)='object'),
    card_id uuid,
    daily_note_id uuid,
    consultation_note_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (dispatch_id, org_id, incident_id, input_version, seq, classroom_id, role)
        REFERENCES agent_dispatch(id, org_id, incident_id, input_version, seq, classroom_id, role),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id),
    FOREIGN KEY (assignee_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (card_id, org_id) REFERENCES cards(id, org_id) ON DELETE SET NULL (card_id),
    FOREIGN KEY (daily_note_id, org_id) REFERENCES daily_notes(id, org_id) ON DELETE SET NULL (daily_note_id),
    FOREIGN KEY (consultation_note_id, org_id) REFERENCES consultation_notes(id, org_id)
        ON DELETE SET NULL (consultation_note_id),
    UNIQUE NULLS NOT DISTINCT (org_id, incident_id, input_version, seq, classroom_id, child_id, kind, purpose)
);
CREATE INDEX agent_reviews_dispatch_idx ON agent_reviews (org_id, dispatch_id);
CREATE INDEX agent_reviews_open_idx ON agent_reviews (org_id, classroom_id, assignee_id, created_at)
    WHERE status IN ('unassigned','pending','in_review','on_hold');

CREATE TABLE event_checks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    dispatch_id uuid NOT NULL,
    classroom_id uuid NOT NULL,
    event_key text NOT NULL CHECK (btrim(event_key) <> ''),
    facts jsonb NOT NULL CHECK (jsonb_typeof(facts)='array'),
    conflicts jsonb NOT NULL CHECK (jsonb_typeof(conflicts)='array'),
    has_conflict boolean GENERATED ALWAYS AS (conflicts <> '[]'::jsonb) STORED,
    source_version bigint NOT NULL CHECK (source_version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    FOREIGN KEY (dispatch_id, org_id, classroom_id) REFERENCES agent_dispatch(id, org_id, classroom_id)
);
CREATE UNIQUE INDEX event_checks_open_idx ON event_checks (org_id, classroom_id, event_key)
    WHERE has_conflict AND resolved_at IS NULL;
    """)


def downgrade():
    op.drop_table("event_checks")
    op.drop_table("agent_reviews")
    op.drop_constraint("consultation_notes_id_org_key", "consultation_notes")
