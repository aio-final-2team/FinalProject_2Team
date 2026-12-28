"""통학버스 노선 시간표(정한 시각에 저절로 출발)와 운행의 시간표·날짜·줄 위 자리를 더해요."""

from alembic import op

revision = "0068"
down_revision = "0067"  # 0067(투약·하원 요청의 날짜) 다음이에요
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE bus_schedules (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id uuid NOT NULL,
            route_id uuid NOT NULL,
            direction text NOT NULL CHECK (direction IN ('inbound','outbound')),
            weekdays smallint[] NOT NULL CHECK (cardinality(weekdays) > 0 AND weekdays <@ '{1,2,3,4,5,6,7}'),
            depart_at time NOT NULL,
            teacher_id uuid NOT NULL,
            enabled boolean NOT NULL DEFAULT true,
            FOREIGN KEY (route_id,org_id) REFERENCES bus_routes(id,org_id),
            FOREIGN KEY (teacher_id,org_id) REFERENCES users(id,org_id),
            UNIQUE (route_id,direction,depart_at),
            UNIQUE (id,org_id)
        );
        ALTER TABLE bus_runs
            ADD COLUMN schedule_id uuid,
            ADD COLUMN service_date date,
            ADD COLUMN progress double precision CHECK (progress >= 0),
            ADD CONSTRAINT bus_runs_schedule_fk FOREIGN KEY (schedule_id,org_id) REFERENCES bus_schedules(id,org_id),
            ADD CONSTRAINT bus_runs_schedule_date CHECK ((schedule_id IS NULL) = (service_date IS NULL)),
            ADD CONSTRAINT bus_runs_once_a_day UNIQUE (schedule_id,service_date);
    """)


def downgrade():
    op.execute("ALTER TABLE bus_runs DROP COLUMN progress, DROP COLUMN service_date, DROP COLUMN schedule_id")
    op.drop_table("bus_schedules")
