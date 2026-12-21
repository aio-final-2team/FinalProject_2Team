"""업무·운행·변환·백업·지원 DB 자격과 조회 범위를 분리한다."""

from alembic import op
from sqlalchemy import text
from psycopg import sql

from app.core.field_crypto import keyring
from app.maintenance.bootstrap_roles import bootstrap, passwords_from_env

revision = "0060"
down_revision = "0057"
branch_labels = depends_on = None

ROLES = ("app", "bus", "migration", "backup", "support")
LOCATION_TABLES = ("bus_runs", "bus_positions")
# 이 판의 고정 QA 원만 가상 운행 이력을 다시 채울 수 있다.
QA_IDS = ('16f3ea16-0852-5863-80ae-f154aa978842', 'd3733c9a-a40e-5661-aab2-e81bec286c82', '3585e44b-f314-515e-8958-bad1d09b8c5f', '0255b99b-3467-55ec-8299-36a4b5b9e8d1', '3d7b6a61-1c33-51d5-ad84-346f185d981d')


def execute(statement, *identifiers):
    op.get_bind().exec_driver_sql(sql.SQL(statement).format(
        *(sql.Identifier(value) for value in identifiers)).as_string())


def lock_tables(c):
    # ANALYZE가 pg_class를 갱신하기 전에 표 잠금을 먼저 얻어 소유권/ACL 변경과의 교착을 막는다.
    tables = c.scalar(text("""SELECT string_agg(format('%I.%I',n.nspname,t.relname),',' ORDER BY t.relname)
        FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND t.relkind IN ('r','p')"""))
    if tables:
        c.exec_driver_sql(f"LOCK TABLE {tables} IN ACCESS EXCLUSIVE MODE")


def revoke_column_privileges(c):
    # 표 ACL 회수만으로는 기존 열별 GRANT가 없어지지 않는다.
    for table, columns in c.execute(text("""SELECT o.name,string_agg(quote_ident(a.attname),',')
        FROM pii_admin.owners o JOIN pg_attribute a ON a.attrelid=to_regclass(CASE WHEN o.kind IN ('TABLE','VIEW') THEN o.name END)
        WHERE o.kind IN ('TABLE','VIEW') AND a.attnum>0 AND NOT a.attisdropped GROUP BY o.name""")):
        c.exec_driver_sql(f"REVOKE ALL ({columns}) ON TABLE {table} FROM "
                          "PUBLIC,yuchion_app,yuchion_bus,yuchion_backup,yuchion_support")

def reset_default_acls(c):
    for owner, namespace, objects in c.execute(text(
            "SELECT DISTINCT name,namespace,objects FROM pii_admin.default_acls")):
        scope = "" if namespace == 0 else " IN SCHEMA public"
        execute(f"ALTER DEFAULT PRIVILEGES FOR ROLE {{}}{scope} REVOKE ALL ON {objects} "
                "FROM PUBLIC,yuchion_bus,yuchion_support" +
                (",yuchion_app,yuchion_backup" if namespace else ""), owner)


def upgrade():
    # 역할 변경도 키·비밀번호가 없는 배포를 조용히 건너뛰지 않는다.
    keyring()
    passwords = passwords_from_env()
    c = op.get_bind()
    bootstrap(c, passwords)

    lock_tables(c)
    op.execute("CREATE SCHEMA pii_admin AUTHORIZATION yuchion_migration")
    op.execute("REVOKE ALL ON SCHEMA pii_admin FROM PUBLIC")
    op.execute("CREATE TABLE pii_admin.owners(kind text, name text, owner_name text)")
    c.execute(text("INSERT INTO pii_admin.owners SELECT 'SCHEMA','public',pg_get_userbyid(nspowner) "
                   "FROM pg_namespace WHERE nspname='public'"))
    c.execute(text("""INSERT INTO pii_admin.owners
        SELECT CASE relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW' ELSE 'TABLE' END,
               quote_ident(n.nspname)||'.'||quote_ident(relname),pg_get_userbyid(relowner)
        FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND relkind IN ('r','p','S','v')
          AND NOT EXISTS(SELECT 1 FROM pg_depend WHERE classid='pg_class'::regclass AND objid=t.oid AND deptype='e')
    """))
    # 기존 PUBLIC ACL도 저장해서 되돌릴 때 사용자 지정 권한을 잃지 않는다.
    c.execute(text("""CREATE TABLE pii_admin.acls AS
        SELECT format('GRANT %s ON %s %s TO %s%s',a.privilege_type,
            CASE t.relkind WHEN 'S' THEN 'SEQUENCE' ELSE 'TABLE' END,o.name,
            CASE a.grantee WHEN 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(a.grantee)) END,
            CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END) AS statement
        FROM pii_admin.owners o JOIN pg_class t ON t.oid=to_regclass(
            CASE WHEN o.kind IN ('TABLE','VIEW','SEQUENCE') THEN o.name END)
        CROSS JOIN LATERAL aclexplode(t.relacl) a WHERE o.kind IN ('TABLE','VIEW','SEQUENCE')
        UNION ALL
        SELECT format('GRANT %s ON SCHEMA public TO %s%s',a.privilege_type,
            CASE a.grantee WHEN 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(a.grantee)) END,
            CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END)
        FROM pg_namespace n CROSS JOIN LATERAL aclexplode(n.nspacl) a WHERE n.nspname='public'
        UNION ALL
        SELECT format('GRANT %s (%I) ON TABLE %s TO %s%s',a.privilege_type,col.attname,o.name,
            CASE a.grantee WHEN 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(a.grantee)) END,
            CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END)
        FROM pii_admin.owners o JOIN pg_attribute col ON col.attrelid=to_regclass(o.name)
        CROSS JOIN LATERAL aclexplode(col.attacl) a WHERE o.kind IN ('TABLE','VIEW')
    """))
    c.execute(text("""INSERT INTO pii_admin.owners
        SELECT 'FUNCTION',p.oid::regprocedure::text,pg_get_userbyid(proowner)
        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'
          AND NOT EXISTS(SELECT 1 FROM pg_depend WHERE classid='pg_proc'::regclass AND objid=p.oid AND deptype='e')
    """))
    # 생성자별 전역·public 기본 ACL을 함께 보존한다. 전역 GRANT는 스키마 REVOKE만으로 없어지지 않는다.
    c.execute(text("""CREATE TABLE pii_admin.default_acls AS
        WITH creators AS (
            SELECT owner_name AS name FROM pii_admin.owners
            UNION SELECT current_user UNION SELECT 'yuchion_migration'
        ), scopes AS (SELECT 0::oid AS oid UNION SELECT 'public'::regnamespace::oid),
        kinds(kind,objects) AS (VALUES ('r','TABLES'),('S','SEQUENCES'),('f','FUNCTIONS'))
        SELECT creators.name,scopes.oid AS namespace,kinds.objects,
            CASE WHEN a.grantee IS NOT NULL THEN format('ALTER DEFAULT PRIVILEGES FOR ROLE %I%s GRANT %s ON %s TO %s%s',creators.name,
                CASE WHEN scopes.oid=0 THEN '' ELSE ' IN SCHEMA public' END,a.privilege_type,kinds.objects,
                CASE a.grantee WHEN 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(a.grantee)) END,
                CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END) END AS statement
        FROM creators CROSS JOIN scopes CROSS JOIN kinds
        LEFT JOIN pg_default_acl d ON d.defaclrole=creators.name::regrole
            AND d.defaclnamespace=scopes.oid AND d.defaclobjtype=kinds.kind::"char"
        LEFT JOIN LATERAL aclexplode(NULLIF(COALESCE(d.defaclacl,
            CASE WHEN scopes.oid=0 THEN acldefault((CASE kinds.kind WHEN 'S' THEN 's' ELSE kinds.kind END)::"char",creators.name::regrole)
                 ELSE NULL END),'{}'::aclitem[])) a ON true
    """))
    reset_default_acls(c)
    for kind, name, _ in c.execute(text("SELECT * FROM pii_admin.owners ORDER BY kind='SEQUENCE',kind,name")):
        # 이름·종류는 PostgreSQL 카탈로그가 만든 식별자/함수 서명이다.
        c.exec_driver_sql(f"ALTER {kind} {name} OWNER TO yuchion_migration")
    op.execute("ALTER TABLE pii_admin.owners OWNER TO yuchion_migration")
    op.execute("ALTER TABLE pii_admin.acls OWNER TO yuchion_migration")
    op.execute("ALTER TABLE pii_admin.default_acls OWNER TO yuchion_migration")
    op.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC,yuchion_app,yuchion_bus,yuchion_backup,yuchion_support")
    op.execute("GRANT USAGE ON SCHEMA public TO yuchion_app,yuchion_bus,yuchion_backup")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC,yuchion_app,yuchion_bus,yuchion_backup,yuchion_support")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC,yuchion_app,yuchion_bus,yuchion_backup,yuchion_support")
    revoke_column_privileges(c)
    op.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO yuchion_app")
    op.execute("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO yuchion_app")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public,pii_admin TO yuchion_backup")
    op.execute("GRANT USAGE ON SCHEMA pii_admin TO yuchion_backup")
    op.execute("GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO yuchion_backup")
    # 운행은 앱을 상속하지 않고 필요한 표/열과 이력·알림 INSERT만 받는다.
    op.execute("GRANT SELECT ON bus_routes,bus_stops,bus_stop_children,child_guardians,user_settings TO yuchion_bus")
    op.execute("GRANT UPDATE(id) ON bus_routes TO yuchion_bus")  # 시작 시 FOR UPDATE 잠금
    op.execute("GRANT SELECT(id,org_id) ON children TO yuchion_bus")
    op.execute("GRANT SELECT(id,org_id,role,is_active) ON users TO yuchion_bus")
    op.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON bus_run_alerts TO yuchion_bus")
    op.execute("GRANT INSERT ON events TO yuchion_bus")  # 운행 이력만 추가
    op.execute("GRANT SELECT(id,org_id,card_id,created_at) ON events TO yuchion_bus")
    op.execute("GRANT USAGE ON SCHEMA pii_admin TO yuchion_bus")
    op.execute("""CREATE FUNCTION pii_admin.enqueue_bus_notification(org uuid, recipient uuid, title text,
        body text, key text, deliver timestamptz) RETURNS TABLE(id bigint,org_id uuid,deliver_after timestamptz) LANGUAGE sql SECURITY DEFINER
        SET search_path=pg_catalog AS $$
        INSERT INTO public.notifications(org_id,recipient_id,kind,title,body,dedupe_key,deliver_after)
        VALUES (org,recipient,'bus_arriving',title,body,key,deliver) ON CONFLICT (dedupe_key) DO NOTHING
        RETURNING notifications.id,notifications.org_id,notifications.deliver_after
        $$""")
    op.execute("ALTER FUNCTION pii_admin.enqueue_bus_notification(uuid,uuid,text,text,text,timestamptz) OWNER TO yuchion_migration")
    op.execute("REVOKE ALL ON FUNCTION pii_admin.enqueue_bus_notification(uuid,uuid,text,text,text,timestamptz) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION pii_admin.enqueue_bus_notification(uuid,uuid,text,text,text,timestamptz) TO yuchion_bus")
    op.execute("""CREATE FUNCTION pii_admin.missing_bus_alerts(org uuid, route uuid, direction text, run uuid)
        RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT count(*) FROM public.bus_stop_children a JOIN public.bus_stops s ON s.id=a.stop_id
        JOIN public.child_guardians g ON g.child_id=a.child_id AND g.org_id=org
        JOIN public.users u ON u.id=g.user_id AND u.org_id=g.org_id AND u.role='parent' AND u.is_active
        WHERE s.route_id=route AND a.direction=missing_bus_alerts.direction AND NOT EXISTS (
            SELECT FROM public.notifications n WHERE n.org_id=org
              AND n.dedupe_key=concat('bus:',CAST(run AS text),':',a.child_id,':',u.id))
        $$""")
    op.execute("ALTER FUNCTION pii_admin.missing_bus_alerts(uuid,uuid,text,uuid) OWNER TO yuchion_migration")
    op.execute("REVOKE ALL ON FUNCTION pii_admin.missing_bus_alerts(uuid,uuid,text,uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION pii_admin.missing_bus_alerts(uuid,uuid,text,uuid) TO yuchion_bus")
    op.execute("GRANT USAGE,SELECT ON SEQUENCE events_id_seq,notifications_id_seq TO yuchion_bus")
    for table in LOCATION_TABLES:
        execute("REVOKE ALL ON TABLE {} FROM yuchion_app", table)
        execute("GRANT SELECT,INSERT,UPDATE,DELETE ON TABLE {} TO yuchion_bus", table)
    op.execute("GRANT DELETE ON bus_runs TO yuchion_app")
    op.execute("GRANT SELECT(id,org_id,route_id,direction,status,started_at,ended_at,teacher_id) ON bus_runs TO yuchion_app")
    op.execute("REVOKE ALL ON SEQUENCE bus_positions_id_seq FROM yuchion_app")
    op.execute("GRANT USAGE,SELECT ON SEQUENCE bus_positions_id_seq TO yuchion_bus")
    op.execute("REVOKE INSERT,UPDATE,DELETE ON alembic_version FROM yuchion_app")
    op.execute("CREATE SCHEMA support AUTHORIZATION yuchion_migration")
    op.execute("REVOKE ALL ON SCHEMA support FROM PUBLIC")
    op.execute("""CREATE VIEW support.request_counts WITH (security_barrier=true) AS
        SELECT org_id,status,count(*) AS request_count FROM public.requests GROUP BY org_id,status""")
    op.execute("""CREATE VIEW support.bus_route_counts WITH (security_barrier=true) AS
        SELECT r.org_id,r.id AS route_id,b.status,count(b.id) AS run_count FROM public.bus_routes r
        LEFT JOIN public.bus_runs b ON b.route_id=r.id AND b.org_id=r.org_id GROUP BY r.org_id,r.id,b.status""")
    for view in ("request_counts", "bus_route_counts"):
        execute("ALTER VIEW support.{} OWNER TO yuchion_migration", view)
    op.execute("GRANT USAGE ON SCHEMA support TO yuchion_support,yuchion_backup")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA support TO yuchion_support,yuchion_backup")
    # 정리·QA는 앱 연결 한 개로 처리하고, 원본 위치 읽기는 열지 않는다.
    op.execute("GRANT USAGE ON SCHEMA pii_admin TO yuchion_app")
    op.execute("""CREATE FUNCTION pii_admin.location_count(org uuid, erase boolean) RETURNS bigint
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE n bigint;
        BEGIN
            IF erase THEN
                DELETE FROM public.bus_positions WHERE org_id=org;
                GET DIAGNOSTICS n = ROW_COUNT;
            ELSE
                SELECT count(*) INTO n FROM public.bus_positions WHERE org_id=org;
            END IF;
            RETURN n;
        END $$""")
    op.execute("""CREATE FUNCTION pii_admin.prepare_qa_locations() RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        BEGIN
            CREATE TEMP TABLE bus_runs (LIKE public.bus_runs INCLUDING ALL) ON COMMIT DROP;
            CREATE TEMP TABLE bus_positions (LIKE public.bus_positions INCLUDING ALL) ON COMMIT DROP;
            GRANT ALL ON pg_temp.bus_runs,pg_temp.bus_positions TO yuchion_app;
            GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA pg_temp TO yuchion_app;
        END $$""")
    allowed = ",".join("'" + value + "'::uuid" for value in QA_IDS)
    op.execute("""CREATE FUNCTION pii_admin.insert_qa_bus_run(row_data jsonb) RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        BEGIN
            IF (row_data->>'org_id')::uuid IS NULL OR (row_data->>'org_id')::uuid NOT IN (""" + allowed + """)
                OR row_data->>'status' IS DISTINCT FROM 'ended' THEN
                RAISE EXCEPTION 'QA 운행 이력만 채울 수 있어요.' USING ERRCODE='42501';
            END IF;
            INSERT INTO public.bus_runs SELECT * FROM jsonb_populate_record(NULL::public.bus_runs,row_data);
        END $$""")
    for signature in ("location_count(uuid,boolean)", "prepare_qa_locations()", "insert_qa_bus_run(jsonb)"):
        op.execute(f"ALTER FUNCTION pii_admin.{signature} OWNER TO yuchion_migration")
        op.execute(f"REVOKE ALL ON FUNCTION pii_admin.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION pii_admin.{signature} TO yuchion_app")
    # 다음 마이그레이션 객체도 앱은 DML만, 백업은 읽기만 받는다.
    for owner in {"yuchion_migration", c.scalar(text("SELECT current_user"))}:
        execute("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT SELECT,INSERT,UPDATE,DELETE "
                "ON TABLES TO yuchion_app", owner)
        execute("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT USAGE,SELECT "
                "ON SEQUENCES TO yuchion_app", owner)
        execute("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT SELECT ON TABLES TO yuchion_backup", owner)
        execute("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT SELECT ON SEQUENCES TO yuchion_backup", owner)


def downgrade():
    keyring()
    c = op.get_bind()
    if not c.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")):
        raise RuntimeError("0060 되돌리기는 기존 DB 관리자 자격이 필요해요.")
    lock_tables(c)
    op.execute("DROP SCHEMA support CASCADE")
    reset_default_acls(c)
    for role in ("app", "bus", "migration", "support"):
        for setting in ("log_min_error_statement", "log_statement", "log_error_verbosity"):
            execute(f"ALTER ROLE {{}} IN DATABASE {{}} RESET {setting}", "yuchion_" + role, c.engine.url.database)
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM yuchion_app,yuchion_bus,yuchion_backup,yuchion_support")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM yuchion_app,yuchion_bus,yuchion_backup,yuchion_support")
    revoke_column_privileges(c)
    for kind, name, owner in c.execute(text("SELECT * FROM pii_admin.owners ORDER BY kind='SEQUENCE',kind,name")):
        c.exec_driver_sql(sql.SQL(f"ALTER {kind} {name} OWNER TO {{}}").format(sql.Identifier(owner)).as_string())
    # 0060 뒤 준비된 체크포인트 등도 원 public 소유자로 돌린다.
    owner = c.scalar(text("SELECT owner_name FROM pii_admin.owners WHERE kind='SCHEMA' AND name='public'"))
    for kind, name in c.execute(text("""SELECT CASE relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW' ELSE 'TABLE' END,
        format('%I.%I',n.nspname,t.relname) FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND relkind IN ('r','p','S','v') AND relowner='yuchion_migration'::regrole
        ORDER BY relkind='S'""")):
        c.exec_driver_sql(sql.SQL(f"ALTER {kind} {name} OWNER TO {{}}").format(sql.Identifier(owner)).as_string())
    op.execute("REVOKE ALL ON SCHEMA public FROM yuchion_app,yuchion_bus,yuchion_backup,yuchion_support")
    for statement in c.scalars(text("SELECT statement FROM pii_admin.acls")):
        c.exec_driver_sql(statement)
    for statement in c.scalars(text("SELECT statement FROM pii_admin.default_acls WHERE statement IS NOT NULL")):
        c.exec_driver_sql(statement)
    op.execute("DROP SCHEMA pii_admin CASCADE")
    # 로그인 역할은 클러스터 공용이라 다른 DB를 손대지 않고 현재 DB 권한만 회수한다.
