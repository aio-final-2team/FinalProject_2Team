"""재발급 토큰 회전 기록의 메모리 판. DB 판(modules/accounts/refresh_tokens.py)과 같은 규칙이에요."""

from contextlib import contextmanager

from app.mock import store


class _Session:
    def __init__(self, rows):
        self.rows = rows

    def lock(self, key):
        return self.rows.get(key)

    def insert(self, row):
        self.rows.setdefault(row["id"], {**row, "used_at": None, "replaced_by": None, "revoked_at": None})

    def use(self, key, now, replaced_by):
        self.rows[key].update(used_at=now, replaced_by=replaced_by)

    def revoke(self, family_id, now):
        for row in self.rows.values():
            if row["family_id"] == family_id and row["revoked_at"] is None:
                row["revoked_at"] = now

    def purge(self, now, limit=100):
        for key in [k for k, r in sorted(self.rows.items(), key=lambda i: i[1]["expires_at"]) if r["expires_at"] < now][:limit]:
            del self.rows[key]


@contextmanager
def session():
    with store._lock:
        yield _Session(store.state().refresh_tokens)


def add(row):
    with session() as s:
        s.insert(row)
