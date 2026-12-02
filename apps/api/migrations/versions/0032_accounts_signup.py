"""사람 계정과 원 명단·번호 확인·초대·보호자 승인 요청을 더해요."""

from importlib import import_module

from alembic import op

previous = import_module("apps.api.migrations.versions.0029_class_meetups")
revision = "0032"
down_revision = "0031"
branch_labels = depends_on = None
PREVIOUS_ACTIONS = f"{previous.PREVIOUS_ACTIONS},{previous.NEW_ACTIONS},'bus_arriving'"
PREVIOUS_KINDS = f"{previous.PREVIOUS_KINDS},{previous.NEW_KINDS},'bus_arriving'"
NEW_ACTIONS = """'director_verified','invite_created','invite_revoked','invite_used',
    'join_requested','join_approved','join_rejected','member_withdrawn',
    'classroom_created','classroom_staff_assigned','child_registered','child_updated'"""
DDL = """
CREATE TABLE accounts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    phone text UNIQUE CHECK (phone ~ '^010[0-9]{8}$'),
    phone_verified_at timestamptz,
    display_name text NOT NULL,
    password_hash text,
    kakao_id text UNIQUE,
    token_version integer NOT NULL DEFAULT 0,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    join_failures timestamptz[] NOT NULL DEFAULT '{}',
    CONSTRAINT accounts_credentials_check CHECK (
        NOT is_active OR (phone IS NOT NULL AND (password_hash IS NOT NULL OR kakao_id IS NOT NULL)))
);
ALTER TABLE users ADD COLUMN account_id uuid REFERENCES accounts(id);
ALTER TABLE users ADD COLUMN last_used_at timestamptz;
ALTER TABLE users ALTER COLUMN login_id DROP NOT NULL;
ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL;
ALTER TABLE users ADD CONSTRAINT users_credentials_check CHECK (
    account_id IS NOT NULL OR (login_id IS NOT NULL AND password_hash IS NOT NULL));
ALTER TABLE users ADD CONSTRAINT users_account_id_org_id_role_key UNIQUE (account_id,org_id,role);
CREATE TABLE org_directory (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL CHECK (source IN ('kindergarten','daycare','virtual')),
    source_code text NOT NULL,
    name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('private_kindergarten','public_kindergarten','daycare')),
    address text,
    region text,
    phone text,
    loaded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source,source_code)
);
ALTER TABLE organizations ADD COLUMN directory_id uuid UNIQUE REFERENCES org_directory(id);
ALTER TABLE organizations ADD COLUMN business_no text;
ALTER TABLE organizations ADD COLUMN verified_at timestamptz;
ALTER TABLE organizations ADD COLUMN verified_method text CHECK (verified_method IN ('mock','nts'));
ALTER TABLE children ADD COLUMN birth_date date;
CREATE TABLE phone_verifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    phone text NOT NULL CHECK (phone ~ '^010[0-9]{8}$'),
    purpose text NOT NULL CHECK (purpose IN ('signup')),
    code_hash text NOT NULL,
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    verified_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX phone_verifications_phone_time_idx ON phone_verifications(phone,created_at DESC);
CREATE TABLE invites (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    kind text NOT NULL CHECK (kind IN ('teacher','guardian')),
    phone text NOT NULL CHECK (phone ~ '^010[0-9]{8}$'),
    child_id uuid,
    relation text CHECK (relation IN ('mother','father','grandparent','other')),
    code_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    created_by uuid NOT NULL,
    used_by_account uuid REFERENCES accounts(id),
    used_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (created_by,org_id) REFERENCES users(id,org_id),
    CHECK ((kind='teacher' AND child_id IS NULL AND relation IS NULL)
        OR (kind='guardian' AND child_id IS NOT NULL AND relation IS NOT NULL)),
    UNIQUE (id,org_id)
);
CREATE INDEX invites_phone_time_idx ON invites(phone,created_at DESC);
CREATE TABLE join_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    invite_id uuid NOT NULL UNIQUE,
    account_id uuid NOT NULL REFERENCES accounts(id),
    child_id uuid NOT NULL,
    relation text NOT NULL CHECK (relation IN ('mother','father','grandparent','other')),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
    decided_by uuid,
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (invite_id,org_id) REFERENCES invites(id,org_id),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (decided_by,org_id) REFERENCES users(id,org_id)
);
"""


def upgrade():
    op.execute(DDL)
    previous.replace_check("events", "action", f"{PREVIOUS_ACTIONS},{NEW_ACTIONS}")
    previous.replace_check("notifications", "kind", f"{PREVIOUS_KINDS},'join_requested'")


def downgrade():
    op.execute("DELETE FROM notifications WHERE kind='join_requested'")
    op.execute(f"DELETE FROM events WHERE action IN ({NEW_ACTIONS})")
    previous.replace_check("notifications", "kind", PREVIOUS_KINDS)
    previous.replace_check("events", "action", PREVIOUS_ACTIONS)
    for table in ("join_requests", "invites", "phone_verifications"):
        op.drop_table(table)
    op.drop_column("children", "birth_date")
    for column in ("verified_method", "verified_at", "business_no", "directory_id"):
        op.drop_column("organizations", column)
    op.drop_table("org_directory")
    # 기존 행과 참조는 남겨요. 계정만으로 들어온 소속은 옛 판에서 로그인할 수 없게 돌려요.
    op.execute("""
        UPDATE users SET login_id=coalesce(login_id,'[account:' || id::text || ']'),
            password_hash=coalesce(password_hash,'!account-only'), is_active=false, token_version=token_version+1
        WHERE login_id IS NULL OR password_hash IS NULL
    """)
    op.drop_constraint("users_credentials_check", "users", type_="check")
    op.drop_column("users", "account_id")
    op.drop_column("users", "last_used_at")
    op.alter_column("users", "login_id", nullable=False)
    op.alter_column("users", "password_hash", nullable=False)
    op.drop_table("accounts")
