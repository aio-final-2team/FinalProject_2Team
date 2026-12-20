"""기존 얼굴 갤러리에 보호자 등록분을 구분하고 동의 철회 때 지워요."""
from alembic import op

revision = "0049"
down_revision = "0035"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE INDEX events_face_enrollment_idx ON events(org_id,(detail->>'child_id'),id DESC)
        WHERE detail->>'feature'='face_enrollment'""")
    op.execute("ALTER TABLE face_gallery DROP CONSTRAINT face_gallery_source_check")
    op.execute("""ALTER TABLE face_gallery ADD CONSTRAINT face_gallery_source_check
        CHECK (source IN ('profile','side','confirmed','enrollment'))""")
    op.execute("""CREATE FUNCTION forget_face_enrollment() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.item='child_face' THEN
                DELETE FROM face_gallery f USING child_guardians g
                WHERE f.org_id=OLD.org_id AND g.org_id=f.org_id AND g.child_id=f.child_id
                    AND g.user_id=OLD.user_id AND f.source='enrollment';
            END IF;
            RETURN OLD;
        END $$;
        CREATE TRIGGER face_enrollment_consent_revoked AFTER DELETE OR UPDATE ON user_consents
        FOR EACH ROW EXECUTE FUNCTION forget_face_enrollment()""")
    op.execute("""CREATE FUNCTION forget_unlinked_face_enrollment() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM face_gallery WHERE org_id=OLD.org_id AND child_id=OLD.child_id
                AND source='enrollment';
            RETURN OLD;
        END $$;
        CREATE TRIGGER face_enrollment_guardian_unlinked AFTER DELETE ON child_guardians
        FOR EACH ROW EXECUTE FUNCTION forget_unlinked_face_enrollment()""")


def downgrade():
    op.execute("DROP INDEX events_face_enrollment_idx")
    op.execute("DROP TRIGGER face_enrollment_guardian_unlinked ON child_guardians")
    op.execute("DROP FUNCTION forget_unlinked_face_enrollment()")
    op.execute("DROP TRIGGER face_enrollment_consent_revoked ON user_consents")
    op.execute("DROP FUNCTION forget_face_enrollment()")
    op.execute("DELETE FROM face_gallery WHERE source='enrollment'")
    op.execute("ALTER TABLE face_gallery DROP CONSTRAINT face_gallery_source_check")
    op.execute("""ALTER TABLE face_gallery ADD CONSTRAINT face_gallery_source_check
        CHECK (source IN ('profile','side','confirmed'))""")
