"""모의 영상도 같은 아이 잠금·상태 변경 입구를 써요."""

from contextlib import contextmanager

from app.mock import store


@contextmanager
def session(child_id):
    with store._lock:
        child = store.state().children.get(child_id)
        yield Videos(child.__dict__ if child else None)


def child_id(video_id):
    with store._lock:
        return store.state().growth_videos.get(video_id, {}).get("child_id")


class Videos:
    def __init__(self, child):
        self.child = child

    def get(self, video_id):
        row = store.state().growth_videos.get(video_id)
        return dict(row) if row else None

    def active(self):
        return next((dict(r) for r in store.state().growth_videos.values()
                     if r["child_id"] == self.child["id"] and r["status"] in ("queued", "running")), None)

    def latest(self):
        rows = [r for r in store.state().growth_videos.values() if r["child_id"] == self.child["id"]]
        return dict(max(rows, key=lambda r: (r["created_at"], str(r["id"])))) if rows else None

    def save(self, row):
        store.state().growth_videos[row["id"]] = dict(row)


def delete_child(connection, child_id):
    with store._lock:
        rows = store.state().growth_videos
        removed = [rows.pop(key) for key, row in list(rows.items()) if row["child_id"] == child_id]
        return [row["storage_path"] for row in removed]
