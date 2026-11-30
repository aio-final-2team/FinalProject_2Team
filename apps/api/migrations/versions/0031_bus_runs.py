"""가상 통학버스의 노선·운행·위치와 한 번만 보내는 도착 알림이에요."""

from importlib import import_module

from alembic import op

previous = import_module("apps.api.migrations.versions.0029_class_meetups")
revision = "0031"
down_revision = "0030"
branch_labels = depends_on = None
DDL = """
CREATE TABLE bus_routes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    name text NOT NULL,
    UNIQUE (id,org_id)
);
CREATE TABLE bus_stops (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    route_id uuid NOT NULL,
    stop_order integer NOT NULL CHECK (stop_order > 0),
    name text NOT NULL,
    latitude double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    FOREIGN KEY (route_id,org_id) REFERENCES bus_routes(id,org_id),
    UNIQUE (route_id,stop_order),
    UNIQUE (id,org_id)
);
CREATE TABLE bus_stop_children (
    org_id uuid NOT NULL,
    child_id uuid NOT NULL,
    stop_id uuid NOT NULL,
    direction text NOT NULL CHECK (direction IN ('inbound','outbound')),
    PRIMARY KEY (child_id,direction),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (stop_id,org_id) REFERENCES bus_stops(id,org_id)
);
CREATE TABLE bus_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    route_id uuid NOT NULL,
    direction text NOT NULL CHECK (direction IN ('inbound','outbound')),
    status text NOT NULL DEFAULT 'running' CHECK (status IN ('running','ended')),
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    teacher_id uuid NOT NULL,
    stop_arrivals jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(stop_arrivals)='object'),
    CHECK ((status='running' AND ended_at IS NULL) OR (status='ended' AND ended_at IS NOT NULL AND ended_at>=started_at)),
    FOREIGN KEY (route_id,org_id) REFERENCES bus_routes(id,org_id),
    FOREIGN KEY (teacher_id,org_id) REFERENCES users(id,org_id),
    UNIQUE (id,org_id)
);
CREATE UNIQUE INDEX bus_runs_one_running_idx ON bus_runs(route_id) WHERE status='running';
CREATE TABLE bus_positions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id uuid NOT NULL,
    run_id uuid NOT NULL,
    latitude double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (run_id,org_id) REFERENCES bus_runs(id,org_id)
);
CREATE INDEX bus_positions_run_time_idx ON bus_positions(run_id,id DESC);
CREATE TABLE bus_run_alerts (
    org_id uuid NOT NULL,
    run_id uuid NOT NULL,
    child_id uuid NOT NULL,
    PRIMARY KEY (run_id,child_id),
    FOREIGN KEY (run_id,org_id) REFERENCES bus_runs(id,org_id),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id)
);
"""


def upgrade():
    op.execute(DDL)
    previous.replace_check("events", "action", f"{previous.PREVIOUS_ACTIONS},{previous.NEW_ACTIONS},'bus_arriving'")
    previous.replace_check("notifications", "kind", f"{previous.PREVIOUS_KINDS},{previous.NEW_KINDS},'bus_arriving'")


def downgrade():
    op.execute("DELETE FROM notifications WHERE kind='bus_arriving'")
    op.execute("DELETE FROM events WHERE action='bus_arriving'")
    previous.replace_check("notifications", "kind", f"{previous.PREVIOUS_KINDS},{previous.NEW_KINDS}")
    previous.replace_check("events", "action", f"{previous.PREVIOUS_ACTIONS},{previous.NEW_ACTIONS}")
    for table in ("bus_run_alerts", "bus_positions", "bus_runs", "bus_stop_children", "bus_stops", "bus_routes"):
        op.drop_table(table)
