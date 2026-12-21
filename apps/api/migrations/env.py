"""DDL SQL이 표 정의의 원본이다. autogenerate용 ORM 메타데이터는 두지 않는다."""

from contextlib import nullcontext

from alembic import context

from app.core.db import database_url, role_engine

if context.is_offline_mode():
    context.configure(url=database_url("migration"), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    supplied = context.config.attributes.get("connection")
    with (nullcontext(supplied) if supplied is not None else role_engine("migration").connect()) as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
