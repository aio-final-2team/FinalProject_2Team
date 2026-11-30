"""교사 사진 정리와 원별 얼굴 모음을 저장해요."""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

PREVIOUS_ACTIONS = """'created', 'classified', 'info_requested', 'assigned',
    'reassigned', 'drafted', 'checked', 'returned', 'approved', 'rejected', 'held', 'resumed',
    'escalated', 'instructed', 'sent', 'booked', 'completed', 'tool_called', 'tool_failed',
    'permission_denied', 'parent_confirmed', 'risk_reclassified', 'dismissed',
    'answered_from_saved', 'slot_hold_expired', 'daily_note_drafted', 'daily_note_edited',
    'daily_note_confirmed', 'daily_note_sent', 'agent_requeued', 'consultation_delay_reported',
    'consultation_reminded', 'feed_post_created', 'feed_post_deleted', 'feed_post_hidden', 'photo_scope_changed',
    'message_added', 'out_of_scope_answered', 'cancelled', 'care_updated',
    'daily_note_corrected', 'slot_conflict_reproposed', 'report_acknowledged', 'consent_agreed', 'consultation_mode_changed', 'consultation_joined', 'neighborhood_shared', 'neighborhood_unshared', 'feed_liked', 'feed_unliked', 'feed_comment_created', 'feed_comment_deleted'"""
NEW_ACTIONS = "'class_photo_uploaded', 'class_photo_face_decided', 'class_photo_published', 'feed_face_decided'"
PREVIOUS_KINDS = """'needs_info', 'new_card', 'urgent_complaint', 'uncertain_complaint', 'director_report',
    'on_hold', 'sent_or_booked', 'parent_confirmed', 'completed', 'rejected', 'note_sent', 'slot_hold_expired',
    'hold_resumed', 'consultation_ending', 'consultation_delayed', 'care_requested', 'care_confirmed',
    'parent_message', 'reassigned', 'consultation_booked', 'note_corrected', 'cancelled', 'care_rejected', 'memory_candidate', 'feed_comment'"""

TABLES = """
ALTER TABLE feed_photos ADD COLUMN blur_score double precision, ADD COLUMN similar_photo_ids uuid[] NOT NULL DEFAULT '{}';
CREATE TABLE class_photos (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    classroom_id uuid NOT NULL,
    uploaded_by uuid NOT NULL,
    taken_on date NOT NULL,
    storage_path text NOT NULL UNIQUE,
    media_type text NOT NULL CHECK (media_type IN ('image/jpeg','image/png','image/webp')),
    size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 5242880),
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    blur_score double precision,
    status text NOT NULL DEFAULT 'processing' CHECK (status IN ('processing','blurry','ready','published','removed')),
    published_by uuid,
    published_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (classroom_id,org_id) REFERENCES classrooms(id,org_id),
    FOREIGN KEY (uploaded_by,org_id) REFERENCES users(id,org_id),
    FOREIGN KEY (published_by,org_id) REFERENCES users(id,org_id),
    UNIQUE (id,org_id)
);
CREATE INDEX class_photos_day_idx ON class_photos(org_id,classroom_id,taken_on);
CREATE TABLE class_photo_faces (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    photo_id uuid,
    feed_photo_id uuid,
    box jsonb NOT NULL CHECK (jsonb_array_length(box)=4),
    det double precision NOT NULL CHECK (det BETWEEN 0 AND 1),
    embedding bytea CHECK (octet_length(embedding)=2048),
    decision text NOT NULL CHECK (decision IN ('auto','ambiguous','unknown')),
    candidates jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(candidates)='array'),
    child_id uuid,
    decided_by uuid,
    decided_at timestamptz,
    FOREIGN KEY (photo_id,org_id) REFERENCES class_photos(id,org_id),
    FOREIGN KEY (feed_photo_id,org_id) REFERENCES feed_photos(id,org_id) ON DELETE CASCADE,
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (decided_by,org_id) REFERENCES users(id,org_id),
    UNIQUE (id,org_id),
    UNIQUE (photo_id,child_id),
    UNIQUE (feed_photo_id,child_id),
    CHECK (num_nonnulls(photo_id,feed_photo_id)=1)
);
CREATE TABLE face_gallery (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    child_id uuid NOT NULL,
    embedding bytea NOT NULL CHECK (octet_length(embedding)=2048),
    source text NOT NULL CHECK (source IN ('profile','side','confirmed')),
    source_face_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (source_face_id,org_id) REFERENCES class_photo_faces(id,org_id) ON DELETE CASCADE,
    UNIQUE (source_face_id)
);
CREATE INDEX face_gallery_org_child_idx ON face_gallery(org_id,child_id);
"""


def upgrade():
    op.drop_column("children", "photo_scope")
    op.execute(TABLES)
    op.execute("ALTER TABLE events DROP CONSTRAINT events_action_check")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT events_action_check CHECK (action IN ({PREVIOUS_ACTIONS},{NEW_ACTIONS}))")
    op.execute("ALTER TABLE notifications DROP CONSTRAINT notifications_kind_check")
    op.execute(f"ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN ({PREVIOUS_KINDS},'photo_face_candidate'))")
    op.execute("ALTER TABLE notifications DROP CONSTRAINT notifications_subject_type_check")
    op.execute("ALTER TABLE notifications ADD CONSTRAINT notifications_subject_type_check CHECK (subject_type IN ('daily_note','feed_post','feed_photo'))")


def downgrade():
    op.execute("ALTER TABLE children ADD COLUMN photo_scope text NOT NULL DEFAULT 'family' "
               "CONSTRAINT children_photo_scope_check CHECK (photo_scope IN ('family','class','org'))")
    op.execute("DELETE FROM notifications WHERE kind='photo_face_candidate'")
    op.execute("ALTER TABLE notifications DROP CONSTRAINT notifications_kind_check")
    op.execute(f"ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN ({PREVIOUS_KINDS}))")
    op.execute("ALTER TABLE notifications DROP CONSTRAINT notifications_subject_type_check")
    op.execute("ALTER TABLE notifications ADD CONSTRAINT notifications_subject_type_check CHECK (subject_type IN ('daily_note','feed_post'))")
    op.execute(f"DELETE FROM events WHERE action IN ({NEW_ACTIONS})")
    op.execute("ALTER TABLE events DROP CONSTRAINT events_action_check")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT events_action_check CHECK (action IN ({PREVIOUS_ACTIONS}))")
    for table in ("face_gallery", "class_photo_faces", "class_photos"):
        op.drop_table(table)
    op.drop_column("feed_photos", "similar_photo_ids")
    op.drop_column("feed_photos", "blur_score")
