"""반 사진을 보낼 때 정한 받는 아이(sent_audience)를 남겨요. 이미 보낸 사진은 그때 규칙(얼굴로 나온 아이만)으로 채워요."""

from alembic import op

revision = "0069"
down_revision = "0068"  # 0068(통학버스 시간표) 다음이에요
branch_labels = depends_on = None


def upgrade():
    # NULL = 아직 정하지 않음(보내기 전이거나 얼굴이 없는 사진). 보낸 사진은 볼 때 이 값만 읽어요.
    op.execute("ALTER TABLE class_photos ADD COLUMN sent_audience uuid[]")
    op.execute("""
        UPDATE class_photos p SET sent_audience=ARRAY(
            SELECT f.child_id FROM class_photo_faces f
            WHERE (f.photo_id,f.org_id)=(p.id,p.org_id) AND f.child_id IS NOT NULL ORDER BY f.child_id)
        WHERE p.status='published' AND EXISTS (
            SELECT 1 FROM class_photo_faces f WHERE (f.photo_id,f.org_id)=(p.id,p.org_id))
    """)


def downgrade():
    op.drop_column("class_photos", "sent_audience")
