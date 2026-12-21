"""실제 역할 로그인으로 위치·지원 조회 경계와 운행 동작을 검증한다."""

import importlib
import os
from datetime import timedelta
from contextlib import contextmanager
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.core import db, users
from app.core.field_crypto import reset_keyring
from app.mock import seed


@pytest.fixture
def roles(seeded_db):
    engines = {}
    for role in db.ROLES:
        url = seeded_db.url.set(username=db.ROLES[role], password=os.environ[f"DB_{role.upper()}_PASSWORD"])
        engines[role] = create_engine(url, hide_parameters=True)
    try:
        yield engines
    finally:
        for engine in engines.values():
            engine.dispose()


@contextmanager
def roles_login(engine, role):
    url = engine.url.set(username=db.ROLES[role], password=os.environ[f"DB_{role.upper()}_PASSWORD"])
    login = create_engine(url, hide_parameters=True)
    try:
        with login.connect() as connection:
            yield connection
    finally:
        login.dispose()


def denied(engine, statement):
    with engine.begin() as c, pytest.raises(DBAPIError) as error:
        c.execute(text(statement))
    assert error.value.orig.sqlstate == "42501"


def test_app_cannot_read_locations_or_escalate_but_business_dml_works(roles):
    app = roles["app"]
    for statement in ("DELETE FROM bus_positions", "SELECT * FROM bus_positions", "SELECT stop_arrivals FROM bus_runs",
                      "SELECT row_to_json(r) FROM bus_runs r", "SET ROLE yuchion_bus",
                      "SET ROLE yuchion_migration", "CREATE TABLE public.pii_probe(id int)",
                      "ALTER TABLE children ADD COLUMN pii_probe text",
                      "UPDATE alembic_version SET version_num='0037'",
                      "INSERT INTO bus_runs DEFAULT VALUES"):
        denied(app, statement)
    with app.begin() as c:
        assert c.scalar(text("SELECT count(*) FROM children")) > 0
        assert c.scalar(text("UPDATE children SET display_name=display_name WHERE id=:id RETURNING id"),
                        {"id": seed.CHILD}) == seed.CHILD
        assert c.scalar(text("SELECT count(*) FROM staff_inbox")) >= 0
        assert not any(c.execute(text("SELECT rolsuper,rolcreaterole,rolcreatedb,rolbypassrls "
                                     "FROM pg_roles WHERE rolname=current_user")).one())


def test_support_only_sees_explicit_aggregate_views(roles):
    support = roles["support"]
    for statement in ("SELECT * FROM public.children", "SELECT * FROM public.users",
                      "SELECT * FROM public.accounts", "SELECT * FROM public.bus_runs",
                      "SELECT * FROM public.bus_positions", "SELECT * FROM public.staff_inbox",
                      "SELECT * FROM pii_admin.owners", "SET ROLE yuchion_app",
                      "CREATE TABLE support.pii_probe(id int)", "SELECT public.gen_random_uuid()"):
        denied(support, statement)
    with support.connect() as c:
        result = c.execute(text("SELECT * FROM support.request_counts"))
        assert list(result.keys()) == ["org_id", "status", "request_count"]
        assert result.all()
        result = c.execute(text("SELECT * FROM support.bus_route_counts"))
        assert list(result.keys()) == ["org_id", "route_id", "status", "run_count"]
        assert result.all()


def test_backup_is_read_only_and_migration_owns_schema(roles):
    for table in ("children", "bus_runs", "bus_positions"):
        with roles["backup"].connect() as c:
            assert c.scalar(text(f"SELECT count(*) FROM {table}")) >= 0
    for statement in ("UPDATE children SET display_name='[TEST] 금지'", "SET ROLE yuchion_bus",
                      "CREATE TABLE public.pii_probe(id int)"):
        denied(roles["backup"], statement)
    with roles["migration"].begin() as c:
        c.execute(text("CREATE TABLE public.pii_future_probe(id int)"))
        c.execute(text("INSERT INTO public.pii_future_probe VALUES (1)"))
    try:
        with roles["app"].connect() as c:
            assert c.scalar(text("SELECT id FROM pii_future_probe")) == 1
        with roles["backup"].connect() as c:
            assert c.scalar(text("SELECT id FROM pii_future_probe")) == 1
        denied(roles["support"], "SELECT * FROM public.pii_future_probe")
    finally:
        with roles["migration"].begin() as c:
            c.execute(text("DROP TABLE public.pii_future_probe"))


def test_bus_credentials_preserve_responses_alerts_and_atomic_cleanup(roles, monkeypatch):
    from app.api.schemas.bus import PositionIn
    from app.core import bus as rules
    from app.modules.bus import bus

    teacher, parent = users.get_user(seed.TEACHER), users.get_user(seed.PARENT)
    for role in ("app", "bus"):
        monkeypatch.setenv(f"DB_{role.upper()}_URL", roles[role].url.render_as_string(hide_password=False))
    monkeypatch.setattr(db, "get_engine", lambda: roles["app"])
    db.role_engine.cache_clear()
    try:
        clock = [rules.now()]
        monkeypatch.setattr(rules, "now", lambda: clock[0])
        assert bus.routes(teacher)["items"]
        run = bus.start(teacher, seed.BUS_ROUTE, "inbound")
        assert set(run) == {"id", "route_id", "direction", "status", "started_at", "ended_at", "stop_arrivals"}
        assert bus.child(parent, seed.CHILD)["running"] is True
        stops = bus.routes(teacher)["items"][0]["stops"]
        for stop in stops:
            clock[0] += timedelta(seconds=30)
            result = bus.update(teacher, run["id"], PositionIn(latitude=stop["latitude"], longitude=stop["longitude"]))
        assert result["status"] == "ended" and len(result["stop_arrivals"]) == len(stops)
        assert bus.child(parent, seed.CHILD) == {"running": False}
        with roles["bus"].connect() as c:
            assert c.scalar(text("SELECT count(*) FROM bus_positions WHERE run_id=:id"), run) == 0
        with db.transaction() as c:
            assert c.scalar(text("SELECT count(*) FROM notifications WHERE kind='bus_arriving'")) > 0
        denied(roles["app"], "SELECT * FROM bus_positions")
    finally:
        db.role_engine("bus").dispose()
        db.role_engine.cache_clear()


def test_role_upgrade_requires_keys_and_all_passwords(seeded_db, monkeypatch):
    revision = importlib.import_module("apps.api.migrations.versions.0060_pii_roles")
    with monkeypatch.context() as patch:
        patch.delenv("PII_KEYS")
        reset_keyring()
        with pytest.raises(RuntimeError, match="PII_KEYS"):
            revision.upgrade()
    reset_keyring()
    with monkeypatch.context() as patch:
        patch.delenv("DB_SUPPORT_PASSWORD")
        with pytest.raises(KeyError, match="DB_SUPPORT_PASSWORD"):
            revision.upgrade()


def test_qa_template_and_org_cleanup_keep_one_app_transaction(roles, monkeypatch):
    from app.maintenance.purge_org import delete_in
    from db.seeds.qa_orgs import signup_accounts, template

    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    monkeypatch.setenv("DB_APP_URL", roles["app"].url.render_as_string(hide_password=False))
    with roles["app"].begin() as c:
        source = template(c)
        assert source["bus_routes"] and source["users"]
        point = c.begin_nested()
        accounts = signup_accounts(c, seed.ORG)
        deleted = delete_in(c, seed.ORG, accounts)
        assert "bus_positions" in deleted and "bus_runs" in deleted
        assert c.scalar(text("SELECT count(*) FROM organizations WHERE id=:id"), {"id": seed.ORG}) == 0
        point.rollback()
        assert c.scalar(text("SELECT count(*) FROM organizations WHERE id=:id"), {"id": seed.ORG}) == 1


def test_prepared_legacy_store_is_usable_without_runtime_ddl(roles, monkeypatch):
    import psycopg
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from app.maintenance.db_prepare import prepare

    monkeypatch.setenv("DB_MIGRATION_URL", roles["migration"].url.render_as_string(hide_password=False))
    prepare()
    url = roles["app"].url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(url, autocommit=True, row_factory=dict_row) as c:
        assert PostgresSaver(c).get_tuple({"configurable": {"thread_id": "[TEST] pii-role"}}) is None
    denied(roles["app"], "CREATE TABLE public.checkpoint_probe(id int)")
    # 기동 준비용 관리 표는 다른 카탈로그 시험에 남기지 않는다.
    with roles["migration"].begin() as c:
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints", "checkpoint_migrations"):
            c.execute(text(f"DROP TABLE {table}"))


def test_role_ownership_and_data_survive_upgrade_downgrade_upgrade(seeded_db, alembic_config):
    with seeded_db.connect() as c:
        count = c.scalar(text("SELECT count(*) FROM children"))
    command.downgrade(alembic_config, "0057")
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM children")) == count
        assert c.scalar(text("SELECT to_regnamespace('support')")) is None
        assert c.scalar(text("SELECT pg_get_userbyid(relowner)=current_user FROM pg_class "
                             "WHERE oid='children'::regclass"))
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM children")) == count
        assert c.scalar(text("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='children'::regclass")) == "yuchion_migration"


def test_downgrade_restores_existing_public_acl(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0057")
    with seeded_db.begin() as c:
        c.execute(text("GRANT SELECT ON bus_positions TO PUBLIC"))
        c.execute(text("GRANT SELECT(latitude) ON bus_positions TO yuchion_app"))
        c.execute(text("GRANT USAGE,CREATE ON SCHEMA public TO yuchion_app,yuchion_bus,yuchion_backup,yuchion_support"))
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as c:
        assert not c.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_class t,aclexplode(t.relacl) a "
                                 "WHERE t.oid='bus_positions'::regclass AND a.grantee=0)"))
    with roles_login(seeded_db, "app") as c:
        with pytest.raises(DBAPIError) as error:
            c.execute(text("SELECT latitude FROM bus_positions"))
        assert error.value.orig.sqlstate == "42501"
    with roles_login(seeded_db, "support") as c:
        with pytest.raises(DBAPIError) as error:
            c.execute(text("SELECT public.gen_random_uuid()"))
        assert error.value.orig.sqlstate == "42501"
    with roles_login(seeded_db, "app") as c:
        with pytest.raises(DBAPIError) as error:
            c.execute(text("CREATE TABLE public.pii_acl_probe(id int)"))
        assert error.value.orig.sqlstate == "42501"
    command.downgrade(alembic_config, "0057")
    with seeded_db.begin() as c:
        assert c.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_class t,aclexplode(t.relacl) a "
                             "WHERE t.oid='bus_positions'::regclass AND a.grantee=0 AND privilege_type='SELECT')"))
        assert c.scalar(text("SELECT has_column_privilege('yuchion_app','bus_positions','latitude','SELECT')"))
        assert c.scalar(text("SELECT has_schema_privilege('yuchion_app','public','CREATE')"))
        assert c.scalar(text("SELECT has_schema_privilege('yuchion_support','public','USAGE')"))
        c.execute(text("REVOKE ALL ON SCHEMA public FROM yuchion_app,yuchion_bus,yuchion_backup,yuchion_support"))
        c.execute(text("REVOKE SELECT(latitude) ON bus_positions FROM yuchion_app"))
        c.execute(text("REVOKE SELECT ON bus_positions FROM PUBLIC"))
    command.upgrade(alembic_config, "head")


def test_bus_cannot_inherit_app_read_authentication_or_write_business_tables(roles):
    for statement in ("SET ROLE yuchion_app", "SET ROLE yuchion_migration", "SELECT * FROM accounts",
                      "SELECT display_name,password_hash,login_id FROM users", "SELECT * FROM children",
                      "SELECT detail FROM events", "SELECT * FROM notifications",
                      "UPDATE children SET display_name=display_name", "DELETE FROM requests"):
        denied(roles["bus"], statement)
    with roles["bus"].connect() as c:
        assert c.scalar(text("SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member "
                             "WHERE r.rolname=current_user")) == 0


def test_app_location_helpers_cannot_seed_real_org_or_running_qa_bus(roles):
    import json
    for row in ({"org_id": str(seed.ORG), "status": "ended"}, {"status": "running"}):
        with roles["app"].begin() as c, pytest.raises(DBAPIError) as error:
            c.execute(text("SELECT pii_admin.insert_qa_bus_run(CAST(:row AS jsonb))"), {"row": json.dumps(row)})
        assert error.value.orig.sqlstate == "42501"


def test_app_qa_population_and_location_cleanup_are_atomic(roles, monkeypatch, tmp_path):
    from dataclasses import replace
    from app.core import media
    from app.core.qa_orgs import QA_ORGS, qa_id
    from app.maintenance.purge_org import delete_in
    from db.seeds import qa_orgs

    settings = replace(qa_orgs.settings, qa_password="[TEST] qa-role-only", media_dir=str(tmp_path))
    monkeypatch.setattr(qa_orgs, "settings", settings)
    monkeypatch.setattr(media, "settings", settings)
    monkeypatch.setenv("DB_APP_URL", roles["app"].url.render_as_string(hide_password=False))
    with roles["app"].begin() as c:
        source = qa_orgs.template(c)
        org = qa_id(QA_ORGS[0]["tag"], seed.ORG)
        assert qa_orgs.populate(c, QA_ORGS[0], source)["children"] > 0
        assert c.scalar(text("SELECT count(*) FROM bus_runs WHERE org_id=:org"), {"org": org}) == 10
        point = c.begin_nested()
        deleted = delete_in(c, org, qa_orgs.signup_accounts(c, org))
        assert deleted["bus_runs"] == 10 and deleted["bus_positions"] == 0
        point.rollback()
        assert c.scalar(text("SELECT count(*) FROM bus_runs WHERE org_id=:org"), {"org": org}) == 10


def test_scoped_location_delete_preserves_other_orgs_and_rolls_back(roles, monkeypatch):
    monkeypatch.setenv("DB_APP_URL", roles["app"].url.render_as_string(hide_password=False))
    with roles["bus"].begin() as c:
        run = c.scalar(text("INSERT INTO bus_runs(org_id,route_id,direction,teacher_id) "
                            "VALUES (:org,:route,'inbound',:teacher) RETURNING id"),
                       {"org": seed.ORG, "route": seed.BUS_ROUTE, "teacher": seed.TEACHER})
        c.execute(text("INSERT INTO bus_positions(org_id,run_id,latitude,longitude) VALUES (:org,:run,37,127)"),
                  {"org": seed.ORG, "run": run})
    with roles["app"].begin() as c:
        point = c.begin_nested()
        assert db.location_count(c, seed.ORG) == 1
        assert db.location_count(c, uuid4(), delete=True) == 0
        assert db.location_count(c, seed.ORG, delete=True) == 1
        assert db.location_count(c, seed.ORG) == 0
        point.rollback()
        assert db.location_count(c, seed.ORG) == 1


def test_downgrade_restores_default_acl_and_removes_new_column_grants(seeded_db, alembic_config):
    command.downgrade(alembic_config, "0057")
    with seeded_db.begin() as c:
        c.execute(text("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO yuchion_app"))
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "0057")
    with seeded_db.begin() as c:
        assert c.scalar(text("SELECT count(*) FROM pg_default_acl d,aclexplode(d.defaclacl) a "
                             "WHERE d.defaclnamespace='public'::regnamespace AND d.defaclrole=current_user::regrole "
                             "AND a.grantee='yuchion_app'::regrole AND a.privilege_type='SELECT'")) == 1
        assert not c.scalar(text("SELECT has_column_privilege('yuchion_bus','users','id','SELECT')"))
        c.execute(text("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT ON TABLES FROM yuchion_app"))
    command.upgrade(alembic_config, "head")


def test_downgrade_waits_for_analyze_before_changing_catalog(seeded_db, alembic_config):
    import time
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        with seeded_db.begin() as analyzer:
            analyzer.execute(text("LOCK TABLE users IN SHARE UPDATE EXCLUSIVE MODE"))
            future = pool.submit(command.downgrade, alembic_config, "0057")
            for _ in range(200):
                with seeded_db.connect() as observer:
                    blocked = observer.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_stat_activity "
                        "WHERE datname=current_database() AND query LIKE 'LOCK TABLE %' AND wait_event_type='Lock')"))
                if blocked:
                    break
                time.sleep(0.05)
            assert blocked, "소유권 변경 전 표 잠금을 기다려야 해요."
            analyzer.execute(text("SET LOCAL statement_timeout='5s'"))
            analyzer.execute(text("ANALYZE users"))
        future.result(timeout=15)
    command.upgrade(alembic_config, "head")


def test_checkpoint_created_after_roles_returns_to_original_owner(seeded_db, alembic_config):
    migration = create_engine(seeded_db.url.set(username='yuchion_migration',
        password=os.environ['DB_MIGRATION_PASSWORD']), hide_parameters=True)
    try:
        with migration.begin() as c:
            c.execute(text('CREATE TABLE checkpoint_owner_probe(id serial PRIMARY KEY)'))
        command.downgrade(alembic_config, '0057')
        with seeded_db.begin() as c:
            assert c.scalar(text("SELECT t.relowner=n.nspowner FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace WHERE t.oid='checkpoint_owner_probe'::regclass"))
            assert c.scalar(text("SELECT t.relowner=n.nspowner FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace WHERE t.oid='checkpoint_owner_probe_id_seq'::regclass"))
            c.execute(text('DROP TABLE checkpoint_owner_probe'))
        command.upgrade(alembic_config, 'head')
    finally:
        migration.dispose()


def test_notification_dedupe_ignores_only_targeted_constraint(roles, seeded_db, monkeypatch):
    from app.modules.notifications.notifications import enqueue
    monkeypatch.setenv('DB_APP_URL', roles['app'].url.render_as_string(hide_password=False))
    with seeded_db.connect() as c:
        at = c.scalar(text('SELECT now()'))
    event = dict(org_id=seed.ORG, id=42, card_id=None, created_at=at)
    with roles['app'].begin() as c:
        enqueue(c, event, None, seed.PARENT, 'new_card', dedupe_key='[TEST] duplicate')
        enqueue(c, event, None, seed.PARENT, 'new_card', dedupe_key='[TEST] duplicate')
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM notifications WHERE dedupe_key='[TEST] duplicate'")) == 1
        existing = c.scalar(text('SELECT min(id) FROM notifications'))
    for role, kind in (('app', 'new_card'), ('bus', 'bus_arriving')):
        with seeded_db.begin() as c:
            c.execute(text("SELECT setval('notifications_id_seq',:id,false)"), {'id': existing})
        try:
            with roles[role].begin() as c, pytest.raises(DBAPIError) as error:
                enqueue(c, event, None, seed.PARENT, kind, dedupe_key='[TEST] primary-key-collision')
            assert error.value.orig.sqlstate == '23505'
        finally:
            with seeded_db.begin() as c:
                c.execute(text("SELECT setval('notifications_id_seq',(SELECT max(id) FROM notifications))"))
