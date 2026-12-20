"""역할별 SQLAlchemy 연결. 트랜잭션 안에서 역할을 바꾸지 않는다."""

import os
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url


ROLES = {name: f"yuchion_{name}" for name in ("app", "bus", "migration", "backup", "support")}


def database_url(role="app"):
    if role == "app" and os.getenv("DB_PROCESS_ROLE") == "migration":
        role = "migration"
    if role not in ROLES:
        raise ValueError("알 수 없는 DB 역할이에요.")
    setting = f"DB_{role.upper()}_URL"
    value = os.getenv(setting)
    separated = bool(os.getenv("DB_APP_URL")) or os.getenv("APP_ENV", "").lower() in ("prod", "production")
    if not value and not separated:
        value = os.getenv("DATABASE_URL")
    if not value:
        raise ValueError(f"{setting}이 필요해요. 역할 전용 PostgreSQL 주소를 넣어 주세요.")
    url = make_url(value)
    if url.drivername not in ("postgresql", "postgresql+psycopg"):
        raise ValueError("DATABASE_URL: PostgreSQL + psycopg 3만 써요.")
    bootstrap = role == "migration" and value == os.getenv("DB_BOOTSTRAP_URL")
    if separated and not bootstrap and not url.password:
        raise ValueError("DB 역할 URL에 비밀번호가 필요해요.")
    if separated and not bootstrap and url.username != ROLES[role]:
        raise ValueError(f"{setting}: {ROLES[role]} 계정이 필요해요.")
    return url.set(drivername="postgresql+psycopg")


@lru_cache(maxsize=1)
def get_engine():
    """프로세스마다 엔진 하나. mock 모드에서는 만들거나 접속하지 않는다."""
    # hide_parameters: SQL 오류 글에 저장하려던 값(글 내용·전화번호)이 찍혀 로그로 가지 않게 해요.
    return create_engine(database_url(), pool_pre_ping=True, hide_parameters=True,
                         connect_args={"options": "-c timezone=Asia/Seoul"})


@contextmanager
def transaction():
    """요청 처리의 SQL을 한 번에 커밋하고, 예외가 나면 되돌린다."""
    with get_engine().begin() as connection:
        yield connection


@lru_cache(maxsize=4)
def role_engine(role):
    if role == "app":
        return get_engine()
    url = database_url(role)
    if not os.getenv(f"DB_{role.upper()}_URL") and not os.getenv("DB_APP_URL") and os.getenv("APP_ENV", "").lower() not in ("prod", "production"):
        return get_engine()
    return create_engine(url, pool_pre_ping=True, hide_parameters=True,
                         connect_args={"options": "-c timezone=Asia/Seoul"})


@contextmanager
def bus_transaction():
    """실시간 위치 처리는 운행 자격으로만 실행한다."""
    with role_engine("bus").begin() as connection:
        yield connection


def location_count(connection, org_id, *, delete=False):
    """앱은 좌표를 읽지 않고 원별 집계·삭제만 같은 트랜잭션에서 한다."""
    from sqlalchemy import text
    if os.getenv("DB_APP_URL"):
        return connection.scalar(text("SELECT pii_admin.location_count(:org,:erase)"),
                                 {"org": org_id, "erase": delete})
    statement = "DELETE FROM bus_positions" if delete else "SELECT count(*) FROM bus_positions"
    result = connection.execute(text(statement + " WHERE org_id=:org"), {"org": org_id})
    return result.rowcount if delete else result.scalar()
