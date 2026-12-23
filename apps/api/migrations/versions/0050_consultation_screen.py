"""상담 녹음 시작 시각과 신청 때 고른 방식을 더하고, 상담실은 대면 예약끼리만 겹치지 않게 막아요."""

from importlib import import_module

from alembic import op

revision = "0050"
down_revision = "0049"
branch_labels = depends_on = None

previous = import_module("apps.api.migrations.versions.0047_review_events")
replace_actions = import_module("apps.api.migrations.versions.0033_note_activities").replace_actions
NEW_ACTIONS = "'consultation_recording_changed'"
ACTIONS = f"{previous.ACTIONS},{NEW_ACTIONS}"


def room_constraint(condition):
    op.execute("ALTER TABLE consultation_bookings DROP CONSTRAINT consultation_bookings_room_id_period_excl")
    op.execute(f"""ALTER TABLE consultation_bookings ADD CONSTRAINT consultation_bookings_room_id_period_excl
        EXCLUDE USING gist (room_id WITH =, period WITH &&) WHERE ({condition})""")


def upgrade():
    op.execute("ALTER TABLE consultation_bookings ADD COLUMN recording_started_at timestamptz")
    op.execute("""ALTER TABLE requests ADD COLUMN consult_mode text, ADD CONSTRAINT requests_consult_mode_check
        CHECK (consult_mode IS NULL OR (type='consultation' AND consult_mode IN ('in_person','video')))""")
    room_constraint("status = 'confirmed' AND mode = 'in_person'")
    replace_actions(ACTIONS)


def downgrade():
    # 옛 제약은 화상도 상담실을 막아요. 겹친 예약은 지우지 않고 사람이 시간을 정리할 때까지 멈춰요.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM consultation_bookings a JOIN consultation_bookings b
                       ON a.room_id=b.room_id AND a.id<b.id AND a.period && b.period
                       WHERE a.status='confirmed' AND b.status='confirmed') THEN
                RAISE EXCEPTION '0049로 내릴 수 없어요. 같은 상담실에 시간이 겹친 화상 예약이 있어요. 예약 시간을 먼저 정리해 주세요.';
            END IF;
        END $$
    """)
    room_constraint("status = 'confirmed'")
    op.execute(f"UPDATE events SET action='checked' WHERE action IN ({NEW_ACTIONS})")
    replace_actions(previous.ACTIONS)
    op.drop_column("requests", "consult_mode")
    op.drop_column("consultation_bookings", "recording_started_at")
