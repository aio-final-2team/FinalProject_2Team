"""AI 호출·채점, 접근 이력, 보호자에게 보낸 알림장 판을 보관한다."""

from importlib import import_module

from alembic import op

revision = "0039"
down_revision = "0037"
branch_labels = depends_on = None
previous = import_module("apps.api.migrations.versions.0037_agent_reviews")
baseline = import_module("apps.api.migrations.versions.0035_child_withdrawn_at")
replace_actions = import_module("apps.api.migrations.versions.0033_note_activities").replace_actions
PREVIOUS_ACTIONS = getattr(previous, "ACTIONS", f"{baseline.PREVIOUS_ACTIONS},'{baseline.NEW_ACTION}'")
NEW_ACTIONS = "'daily_note_regenerated','daily_note_check_resolved'"
ACTIONS = f"{PREVIOUS_ACTIONS},{NEW_ACTIONS}"


def upgrade():
    replace_actions(ACTIONS)
    op.execute("""
CREATE TABLE ai_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid REFERENCES organizations(id),
    child_id uuid,
    feature text NOT NULL,
    role text NOT NULL,
    model text NOT NULL,
    prompt_version text,
    price_version text NOT NULL DEFAULT 'unconfigured',
    retry_stats jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(retry_stats)='object'),
    prompt_tokens integer NOT NULL DEFAULT 0 CHECK (prompt_tokens >= 0),
    completion_tokens integer NOT NULL DEFAULT 0 CHECK (completion_tokens >= 0),
    latency_ms integer NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    retries integer NOT NULL DEFAULT 0 CHECK (retries >= 0),
    outcome text NOT NULL CHECK (outcome IN ('ok','failed','fallback')),
    error_type text,
    check_issue_codes jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(check_issue_codes)='object'),
    memory_ids jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(memory_ids)='array'),
    rule_ids jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(rule_ids)='array'),
    input_chars integer NOT NULL DEFAULT 0 CHECK (input_chars >= 0),
    output_chars integer NOT NULL DEFAULT 0 CHECK (output_chars >= 0),
    output_sha text,
    target_type text,
    target_id text,
    trace_id text,
    detail jsonb CHECK (jsonb_typeof(detail)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, org_id),
    CHECK (child_id IS NULL OR org_id IS NOT NULL),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id)
);
CREATE INDEX ai_runs_created_idx ON ai_runs (created_at);
CREATE INDEX ai_runs_child_idx ON ai_runs (org_id, child_id);
CREATE INDEX ai_runs_target_idx ON ai_runs (org_id, target_type, target_id, created_at);

CREATE TABLE access_logs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id uuid REFERENCES organizations(id),
    user_id uuid,
    role text,
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id text,
    result text NOT NULL DEFAULT 'ok',
    trace_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (user_id IS NULL OR org_id IS NOT NULL),
    FOREIGN KEY (user_id, org_id) REFERENCES users(id, org_id) ON DELETE SET NULL (user_id)
);
CREATE INDEX access_logs_created_idx ON access_logs (created_at);
CREATE INDEX access_logs_resource_idx ON access_logs (org_id, resource_type, created_at);

CREATE TABLE daily_note_sent_versions (
    org_id uuid NOT NULL,
    note_id uuid NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    content jsonb NOT NULL CHECK (jsonb_typeof(content)='object'),
    sent_at timestamptz NOT NULL,
    corrected_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (note_id, version),
    FOREIGN KEY (note_id, org_id) REFERENCES daily_notes(id, org_id) ON DELETE CASCADE
);
CREATE INDEX daily_note_sent_versions_org_idx ON daily_note_sent_versions (org_id);

CREATE TABLE ai_eval_scores (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ai_run_id uuid,
    org_id uuid NOT NULL REFERENCES organizations(id),
    child_id uuid,
    feature text NOT NULL,
    target_type text NOT NULL,
    target_id text NOT NULL,
    judge_model text NOT NULL,
    rubric_version text NOT NULL,
    score numeric NOT NULL,
    criteria jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(criteria)='object'),
    human_sample boolean NOT NULL DEFAULT false,
    human_label text,
    human_note_chars integer CHECK (human_note_chars >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id),
    FOREIGN KEY (ai_run_id, org_id) REFERENCES ai_runs(id, org_id) ON DELETE SET NULL (ai_run_id)
);
CREATE INDEX ai_eval_scores_run_idx ON ai_eval_scores (ai_run_id);
CREATE INDEX ai_eval_scores_created_idx ON ai_eval_scores (created_at);
CREATE INDEX ai_eval_scores_feature_idx ON ai_eval_scores (org_id, feature, created_at);
    """)


def downgrade():
    # 구판에서도 사건의 주체와 시각, 상세 정보는 보존한다.
    op.execute("UPDATE events SET action='drafted' WHERE action='daily_note_regenerated'")
    op.execute("UPDATE events SET action='checked' WHERE action='daily_note_check_resolved'")
    replace_actions(PREVIOUS_ACTIONS)
    op.drop_table("ai_eval_scores")
    op.drop_table("daily_note_sent_versions")
    op.drop_table("access_logs")
    op.drop_table("ai_runs")
