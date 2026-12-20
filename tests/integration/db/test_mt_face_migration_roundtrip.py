"""[TEST] develop 뒤 얼굴 등록 이전을 되돌려도 스키마와 기존 동작이 보존돼요."""

from alembic import command
from sqlalchemy import text

from app.core.db import transaction
from app.mock import seed
from tests.integration.db.test_migrations import schema_dump
from tests.integration.db.test_mt_face_enrollment import client as client, enrolled, gallery, upload


def test_develop_and_enrollment_upgrade_downgrade_upgrade(db_engine, alembic_config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "0035")
    develop_schema = schema_dump()
    command.upgrade(alembic_config, "head")
    face_schema = schema_dump()
    with db_engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0049"
        assert conn.scalar(text("SELECT count(*) FROM pg_trigger WHERE tgname='face_enrollment_consent_revoked'")) == 1
    command.downgrade(alembic_config, "0035")
    assert schema_dump() == develop_schema
    command.upgrade(alembic_config, "head")
    assert schema_dump() == face_schema
    command.downgrade(alembic_config, "base")
    with db_engine.connect() as conn:
        assert conn.scalar(text("""SELECT count(*) FROM pg_tables
            WHERE schemaname='public' AND tablename<>'alembic_version'""")) == 0
    command.upgrade(alembic_config, "head")
    assert schema_dump() == face_schema


def test_consent_update_removes_enrollment_and_preserves_teacher_gallery(client):
    existing = {row.id for row in gallery()}
    assert upload(client).status_code == 202
    assert len(enrolled()) == 5
    with transaction() as conn:
        conn.execute(text("""UPDATE user_consents SET terms_version='[TEST] revoked'
            WHERE user_id=:user AND item='child_face'"""), {"user": seed.PARENT})
    assert not enrolled()
    assert {row.id for row in gallery()} == existing
