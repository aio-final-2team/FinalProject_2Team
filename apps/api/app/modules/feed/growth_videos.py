"""아이 행을 먼저 잠가 영상 접수·완료·퇴소가 엇갈리지 않게 해요."""

from contextlib import contextmanager

from sqlalchemy import text

from app.core.db import transaction


@contextmanager
def session(child_id):
    with transaction() as connection:
        child = connection.execute(text("SELECT * FROM children WHERE id=:id FOR UPDATE"),
                                   {"id": child_id}).mappings().one_or_none()
        yield Videos(connection, child)


def child_id(video_id):
    with transaction() as connection:
        return connection.scalar(text("SELECT child_id FROM growth_videos WHERE id=:id"), {"id": video_id})


class Videos:
    def __init__(self, connection, child):
        self.connection, self.child = connection, child

    def get(self, video_id):
        row = self.connection.execute(text("SELECT * FROM growth_videos WHERE id=:id"),
                                      {"id": video_id}).mappings().one_or_none()
        return dict(row) if row else None

    def active(self):
        video_id = self.connection.scalar(text("""
            SELECT id FROM growth_videos WHERE child_id=:id AND status IN ('queued','running')
        """), {"id": self.child["id"]})
        return self.get(video_id) if video_id else None

    def latest(self):
        video_id = self.connection.scalar(text("""
            SELECT id FROM growth_videos WHERE child_id=:id ORDER BY created_at DESC, id DESC LIMIT 1
        """), {"id": self.child["id"]})
        return self.get(video_id) if video_id else None

    def save(self, row):
        self.connection.execute(text("""
            INSERT INTO growth_videos(id,org_id,child_id,requester_id,status,photo_ids,storage_path,size_bytes,created_at,error)
            VALUES (:id,:org_id,:child_id,:requester_id,:status,:photo_ids,:storage_path,:size_bytes,:created_at,:error)
            ON CONFLICT(id) DO UPDATE SET status=excluded.status,storage_path=excluded.storage_path,
                                         size_bytes=excluded.size_bytes,error=excluded.error
        """), row)


def delete_child(connection, child_id):
    return list(connection.scalars(text("DELETE FROM growth_videos WHERE child_id=:id RETURNING storage_path"),
                                   {"id": child_id}))
