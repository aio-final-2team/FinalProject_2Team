"""감독의 분류 대기·항목별 배정과 사유별 보류를 저장한다."""

from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
CREATE TABLE agent_dispatch (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    incident_id uuid NOT NULL,
    input_version bigint NOT NULL CHECK (input_version > 0),
    seq integer CHECK (seq >= 0),
    work_type text,
    role text,
    source_kind text NOT NULL CHECK (btrim(source_kind) <> ''),
    source_id text NOT NULL CHECK (btrim(source_id) <> ''),
    followup_request_id uuid,
    classroom_id uuid NOT NULL,
    child_id uuid,
    teacher_id uuid,
    evidence_start integer,
    evidence_end integer,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','held','failed','escalated')),
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    lease_until timestamptz,
    trace_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (classroom_id, org_id) REFERENCES classrooms(id, org_id),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id),
    FOREIGN KEY (teacher_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (followup_request_id, org_id) REFERENCES requests(id, org_id),
    UNIQUE (id, org_id),
    UNIQUE (id, org_id, classroom_id),
    UNIQUE (id, org_id, incident_id, input_version, seq, classroom_id, role),
    UNIQUE NULLS NOT DISTINCT (org_id, incident_id, input_version, seq, work_type),
    CHECK ((seq IS NULL) = (work_type IS NULL) AND (seq IS NULL) = (role IS NULL)),
    CHECK ((evidence_start IS NULL AND evidence_end IS NULL) OR
           (seq IS NOT NULL AND evidence_start IS NOT NULL AND evidence_end IS NOT NULL
            AND evidence_start >= 0 AND evidence_end > evidence_start)),
    CONSTRAINT agent_dispatch_route CHECK (
        (role='photo' AND work_type='photo') OR
        (role='note' AND work_type IN ('daily_note','medication','pickup')) OR
        (role='schedule' AND work_type IN ('consultation','consult_prep','consult_summary','event_check')) OR
        (role='reply' AND work_type IN ('inquiry','complaint','correction'))
    )
);
CREATE INDEX agent_dispatch_source_idx ON agent_dispatch (source_kind, source_id);
CREATE INDEX agent_dispatch_open_idx ON agent_dispatch (org_id, lease_until) WHERE status='open';

CREATE TABLE agent_holds (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    dispatch_id uuid NOT NULL,
    code text NOT NULL CHECK (code IN ('H1','H2','H3','H4','H5','H6','H7','H8')),
    reason text NOT NULL,
    evidence jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(evidence)='array'),
    created_at timestamptz NOT NULL DEFAULT now(),
    released_by uuid,
    released_at timestamptz,
    FOREIGN KEY (dispatch_id, org_id) REFERENCES agent_dispatch(id, org_id),
    FOREIGN KEY (released_by, org_id) REFERENCES users(id, org_id),
    CHECK ((released_by IS NULL) = (released_at IS NULL))
);
CREATE UNIQUE INDEX agent_holds_open_idx ON agent_holds (org_id, dispatch_id, code) WHERE released_at IS NULL;
    """)


def downgrade():
    op.drop_table("agent_holds")
    op.drop_table("agent_dispatch")
