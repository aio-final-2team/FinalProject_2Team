"""재발급 토큰 회전 기록(표 refresh_tokens). 토큰 번호(jti)와 쓴 시각만 남기고 토큰 글자는 남기지 않아요."""

from contextlib import contextmanager

from sqlalchemy import text

from app.core.db import transaction

COLUMNS = "id,family_id,user_id,account_id,org_id,expires_at,used_at,replaced_by,revoked_at"


class _Session:
    def __init__(self, connection):
        self.c = connection

    def lock(self, key):
        row = self.c.execute(text(f"SELECT {COLUMNS} FROM refresh_tokens WHERE id=:id FOR UPDATE"),
                             {"id": key}).mappings().one_or_none()
        return dict(row) if row else None

    def insert(self, row):
        self.c.execute(text("""INSERT INTO refresh_tokens(id,family_id,user_id,account_id,org_id,expires_at)
            VALUES (:id,:family_id,:user_id,:account_id,:org_id,:expires_at) ON CONFLICT (id) DO NOTHING"""), row)

    def use(self, key, now, replaced_by):
        self.c.execute(text("UPDATE refresh_tokens SET used_at=:now,replaced_by=:next WHERE id=:id"),
                       {"id": key, "now": now, "next": replaced_by})

    def revoke(self, family_id, now):
        self.c.execute(text("UPDATE refresh_tokens SET revoked_at=:now WHERE family_id=:family AND revoked_at IS NULL"),
                       {"family": family_id, "now": now})

    def purge(self, now, limit=100):
        self.c.execute(text("""DELETE FROM refresh_tokens WHERE id IN (
            SELECT id FROM refresh_tokens WHERE expires_at<:now ORDER BY expires_at LIMIT :limit FOR UPDATE SKIP LOCKED)"""),
                       {"now": now, "limit": limit})


@contextmanager
def session():
    with transaction() as connection:
        yield _Session(connection)


def add(row):
    with session() as s:
        s.insert(row)
