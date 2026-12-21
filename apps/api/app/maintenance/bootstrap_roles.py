"""최초 적용·빈 클러스터 복원에서 동일한 로그인 역할을 준비한다."""

import os
import sys

from psycopg import sql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.startup_errors import StartupConfigurationError

ROLE_PREFIX = "yuchion_"
ROLES = ("app", "bus", "migration", "backup", "support")


def passwords_from_env():
    passwords = {role: os.environ[f"DB_{role.upper()}_PASSWORD"] for role in ROLES}
    if any(not password for password in passwords.values()):
        raise ValueError("DB 역할 비밀번호가 필요해요.")
    return passwords


def bootstrap(c, passwords):
    if not c.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")):
        raise RuntimeError("DB 역할 준비는 기존 DB 관리자 자격이 필요해요.")
    for role, password in passwords.items():
        name = ROLE_PREFIX + role
        existing = c.execute(text("SELECT rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls "
                                  "FROM pg_roles WHERE rolname=:name"), {"name": name}).first()
        if existing and any(existing):
            raise RuntimeError("기존 DB 역할의 관리자 권한을 먼저 분리해 주세요.")
        memberships = c.scalars(text("SELECT parent.rolname FROM pg_auth_members m "
            "JOIN pg_roles member ON member.oid=m.member JOIN pg_roles parent ON parent.oid=m.roleid "
            "WHERE member.rolname=:name"), {"name": name}).all()
        if memberships:
            raise RuntimeError("기존 DB 역할에 허용하지 않은 역할 상속이 있어요.")
        if not existing:
            c.exec_driver_sql(sql.SQL("CREATE ROLE {}").format(sql.Identifier(name)).as_string())
        statement = sql.SQL("ALTER ROLE {} LOGIN INHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB "
                            "NOREPLICATION NOBYPASSRLS PASSWORD {}").format(sql.Identifier(name), sql.Literal(password))
        # 비밀번호 SQL을 Alembic 로그에 남기지 않는다.
        c.connection.driver_connection.execute(statement)

    for role in ("app", "bus", "migration", "support"):
        name = ROLE_PREFIX + role
        for setting, value in (("log_min_error_statement", "panic"), ("log_statement", "none"),
                               ("log_error_verbosity", "terse")):
            c.exec_driver_sql(sql.SQL("ALTER ROLE {} IN DATABASE {} SET {} TO {}").format(
                sql.Identifier(name), sql.Identifier(c.engine.url.database),
                sql.Identifier(setting), sql.Literal(value)).as_string())


def main():
    try:
        passwords = passwords_from_env()
    except (KeyError, ValueError):
        raise StartupConfigurationError("DB_APP_PASSWORD·DB_BUS_PASSWORD·DB_MIGRATION_PASSWORD·DB_BACKUP_PASSWORD·DB_SUPPORT_PASSWORD가 필요해요.") from None
    raw = os.environ.get("DB_BOOTSTRAP_URL")
    if not raw:
        raise StartupConfigurationError("DB_BOOTSTRAP_URL 관리자 주소가 필요해요.")
    if "--upgrade" in sys.argv:
        from alembic import command
        from alembic.config import Config
        os.environ["DB_MIGRATION_URL"] = raw
        command.upgrade(Config("apps/api/alembic.ini"), "head")
        return
    url = make_url(raw).set(drivername="postgresql+psycopg")
    checking = "--check" in sys.argv
    engine = create_engine(url.set(database="postgres") if checking else url, hide_parameters=True)
    try:
        with engine.begin() as c:
            if checking:
                if not c.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")):
                    raise StartupConfigurationError("DB_BOOTSTRAP_URL 관리자 자격이 필요해요.")
            else:
                bootstrap(c, passwords)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
