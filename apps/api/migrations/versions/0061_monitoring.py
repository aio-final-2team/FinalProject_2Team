"""Enable PostgreSQL query statistics and a read-only monitoring role."""

import os

from alembic import op
from sqlalchemy import text

revision = "0061"
down_revision = "0035"
branch_labels = depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'yuchion_monitor') THEN
                CREATE ROLE yuchion_monitor LOGIN;
            END IF;
        END $$
    """)
    op.execute("GRANT pg_monitor TO yuchion_monitor")
    password = os.environ.get("POSTGRES_MONITOR_PASSWORD")
    if password:
        statement = op.get_bind().execute(
            text("SELECT format('ALTER ROLE yuchion_monitor PASSWORD %L', CAST(:password AS text))"),
            {"password": password},
        ).scalar_one()
        op.execute(statement)
    op.execute("""
        DO $$ BEGIN
            EXECUTE format('GRANT CONNECT ON DATABASE %I TO yuchion_monitor', current_database());
        END $$
    """)


def downgrade():
    op.execute("REVOKE pg_monitor FROM yuchion_monitor")
    op.execute("""
        DO $$ BEGIN
            EXECUTE format('REVOKE CONNECT ON DATABASE %I FROM yuchion_monitor', current_database());
        END $$
    """)
    op.execute("DROP ROLE IF EXISTS yuchion_monitor")
    op.execute("DROP EXTENSION IF EXISTS pg_stat_statements")
