"""기존 전역·public 기본 ACL 회수/복구와 역할 로그 설정을 검증한다."""

import os
from datetime import datetime, timezone
import subprocess

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError


def test_existing_global_and_public_defaults_are_revoked_and_restored(seeded_db, alembic_config):
    command.downgrade(alembic_config, '0057')
    owners = ('yuchion_migration', seeded_db.url.username)
    with seeded_db.begin() as c:
        for owner in owners:
            c.execute(text(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" GRANT SELECT ON TABLES TO PUBLIC'))
            c.execute(text(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" GRANT USAGE ON SEQUENCES TO PUBLIC'))
            c.execute(text(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" IN SCHEMA public GRANT SELECT ON TABLES TO yuchion_bus,yuchion_support'))
    command.upgrade(alembic_config, 'head')
    with seeded_db.begin() as c:
        c.execute(text('SET LOCAL ROLE yuchion_migration'))
        c.execute(text('CREATE TABLE public.pii_default_probe(secret text)'))
        c.execute(text('CREATE SEQUENCE public.pii_default_seq'))
        c.execute(text("CREATE FUNCTION public.pii_default_fn() RETURNS text LANGUAGE sql AS $$ SELECT 'private'::text $$"))
        for role in ('yuchion_bus', 'yuchion_support'):
            assert not c.scalar(text("SELECT has_table_privilege(:role,'public.pii_default_probe','SELECT')"), {'role': role})
            assert not c.scalar(text("SELECT has_sequence_privilege(:role,'public.pii_default_seq','USAGE')"), {'role': role})
            assert not c.scalar(text("SELECT has_function_privilege(:role,'public.pii_default_fn()','EXECUTE')"), {'role': role})
        c.execute(text('DROP TABLE public.pii_default_probe'))
        c.execute(text('DROP SEQUENCE public.pii_default_seq'))
        c.execute(text('DROP FUNCTION public.pii_default_fn()'))
    command.downgrade(alembic_config, '0057')
    with seeded_db.begin() as c:
        for owner in owners:
            assert c.scalar(text("SELECT count(*) FROM pg_default_acl d,aclexplode(d.defaclacl) a WHERE d.defaclrole=CAST(:owner AS regrole) AND d.defaclnamespace=0 AND a.grantee=0 AND a.privilege_type='SELECT'"), {'owner': owner}) == 1
            c.execute(text(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" REVOKE SELECT ON TABLES FROM PUBLIC'))
            c.execute(text(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" REVOKE USAGE ON SEQUENCES FROM PUBLIC'))
            c.execute(text(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" IN SCHEMA public REVOKE SELECT ON TABLES FROM yuchion_bus,yuchion_support'))
    command.upgrade(alembic_config, 'head')


def test_role_error_logging_is_terse_without_statement_or_detail(seeded_db, alembic_config):
    marker = 'PII_DB_LOG_PROBE_11230'
    with seeded_db.connect() as c:
        global_settings = c.execute(text("SELECT rolname,rolconfig FROM pg_roles WHERE rolname LIKE 'yuchion_%' ORDER BY rolname")).all()
    since = datetime.now(timezone.utc).isoformat()
    for role in ('app', 'bus', 'migration', 'support'):
        engine = create_engine(seeded_db.url.set(username='yuchion_' + role,
            password=os.environ['DB_' + role.upper() + '_PASSWORD']), hide_parameters=True)
        try:
            with engine.connect() as c:
                assert c.scalar(text('SHOW log_min_error_statement')) == 'panic'
                assert c.scalar(text('SHOW log_statement')) == 'none'
                assert c.scalar(text('SHOW log_error_verbosity')) == 'terse'
                with pytest.raises(DBAPIError):
                    c.execute(text("DO $$ BEGIN RAISE EXCEPTION 'fixed probe' USING DETAIL='" + marker + "'; END $$"))
        finally:
            engine.dispose()
    # 공용 시험 컨테이너의 이번 합성 오류에 대해서만 표지 존재 여부를 검사한다.
    result = subprocess.run(['docker', 'logs', '--since', since, 'yc-test-pg-shared'], capture_output=True, text=True, check=True)
    assert marker not in result.stdout + result.stderr
    command.downgrade(alembic_config, '0057')
    with seeded_db.connect() as c:
        assert c.execute(text("SELECT rolname,rolconfig FROM pg_roles WHERE rolname LIKE 'yuchion_%' ORDER BY rolname")).all() == global_settings
        assert not c.scalar(text("SELECT count(*) FROM pg_db_role_setting s,unnest(s.setconfig) setting WHERE s.setdatabase=(SELECT oid FROM pg_database WHERE datname=current_database()) AND setting ~ '^(log_min_error_statement|log_statement|log_error_verbosity)='"))
    command.upgrade(alembic_config, 'head')
