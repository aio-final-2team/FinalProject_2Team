"""아이로 정하지 않은 얼굴의 특징값과 배포 전에 삭제 표시한 자료의 내용을 지워요."""

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = depends_on = None


def upgrade():
    op.execute("UPDATE feed_posts SET body='(지운 글)' WHERE deleted_at IS NOT NULL")
    op.execute("""UPDATE feed_comments SET body='(지운 글)', deleted_at=coalesce(deleted_at,now())
        WHERE deleted_at IS NOT NULL OR (post_id,org_id) IN
            (SELECT id,org_id FROM feed_posts WHERE deleted_at IS NOT NULL)""")
    op.execute("UPDATE daily_records SET body='' WHERE deleted_at IS NOT NULL")
    op.execute("""DELETE FROM feed_likes l USING feed_posts p
        WHERE (l.post_id,l.org_id)=(p.id,p.org_id) AND p.deleted_at IS NOT NULL""")
    op.execute("""DELETE FROM feed_photo_children t USING feed_photos f, feed_posts p
        WHERE (t.photo_id,t.org_id)=(f.id,f.org_id) AND (f.post_id,f.org_id)=(p.id,p.org_id)
        AND p.deleted_at IS NOT NULL""")
    # 얼굴과 학습 자료는 FK CASCADE로 지워져요. 고아 파일은 media_sweep이 정리해요.
    op.execute("""DELETE FROM feed_photos f USING feed_posts p
        WHERE (f.post_id,f.org_id)=(p.id,p.org_id) AND p.deleted_at IS NOT NULL""")
    op.execute("UPDATE class_photo_faces SET embedding=NULL WHERE embedding IS NOT NULL AND child_id IS NULL")


def downgrade():
    # 지운 특징값·본문·사진 행과 관련 자료는 되살리지 않아요.
    pass
