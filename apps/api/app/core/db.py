"""SQLAlchemy Core 연결. DATABASE_URL만 읽고, 트랜잭션마다 연결을 빌린다."""

import os
from contextlib import contextmanager
from functools import lru_cache
from threading import local

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url


def database_url():
    value = os.getenv("DATABASE_URL")
    if not value:
        raise ValueError("DATABASE_URL이 필요해요. 앱 전용 PostgreSQL 주소를 넣어 주세요.")
    url = make_url(value)
    if url.drivername not in ("postgresql", "postgresql+psycopg"):
        raise ValueError("DATABASE_URL: PostgreSQL + psycopg 3만 써요.")
    return url.set(drivername="postgresql+psycopg")


@lru_cache(maxsize=1)
def get_engine():
    """프로세스마다 엔진 하나. mock 모드에서는 만들거나 접속하지 않는다."""
    # hide_parameters: SQL 오류 글에 저장하려던 값(글 내용·전화번호)이 찍혀 로그로 가지 않게 해요.
    # 한 작업이 연결을 쥔 채 하나를 더 빌리기도 해요. 동시에 도는 작업을 늘리면 풀도 함께 키워요(최대 = 이 값 + 10).
    # prepare_threshold: 조회 계획을 연결에 외워 두면, 켜 둔 채 표에 열을 더했을 때 그 연결의 다음 조회가 500으로 실패해요.
    return create_engine(database_url(), pool_pre_ping=True, hide_parameters=True,
                         pool_size=max(1, int(os.getenv("DB_POOL_SIZE", "5"))),
                         connect_args={"options": "-c timezone=Asia/Seoul", "prepare_threshold": None})


_open = local()


def holding():
    """지금 스레드가 transaction()을 열어 둔 채인지예요. AI를 부르기 전에 봐요(agents/ask.py)."""
    return getattr(_open, "count", 0) > 0


@contextmanager
def transaction():
    """요청 처리의 SQL을 한 번에 커밋하고, 예외가 나면 되돌린다."""
    with get_engine().begin() as connection:
        _open.count = getattr(_open, "count", 0) + 1
        try:
            yield connection
        finally:
            _open.count -= 1


@contextmanager
def single_read():
    """조회 한 문장만 할 때 써요. 한 문장은 그 자체로 한 묶음이라 BEGIN·COMMIT을 따로 보내지 않아요."""
    with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        yield connection
