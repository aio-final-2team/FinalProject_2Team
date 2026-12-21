"""마이그레이션 자격으로 legacy 저장소의 DDL을 기동 전에 준비한다."""

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row

from app.core.db import database_url


def prepare():
    url = database_url("migration").set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(url, autocommit=True, row_factory=dict_row) as connection:
        PostgresSaver(connection).setup()


if __name__ == "__main__":
    prepare()
