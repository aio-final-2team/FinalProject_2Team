"""보호자·반별 읽음 시각과 요약을 저장소에 보관해요."""

from app.core import missed as rules
from app.mock import calendar, feed, meetups, store


def listing(user, classroom_id, *, read=False):
    with store._lock:
        feed.context(user, "class", classroom_id)
        state = store.state()
        saved = state.class_missed_reads.setdefault((classroom_id, user.id), {"read_at": None})
        if read:
            saved.update(read_at=store.now(), cache_key="", summary=None)
            return {"read_at": saved["read_at"]}
        posts = sorted((p for p in state.feed_posts.values() if p["org_id"] == user.org_id
                       and p["lane"] == "class" and p["classroom_id"] == classroom_id and p["status"] == "published"
                       and not p["deleted_at"] and (saved["read_at"] is None or p["created_at"] > saved["read_at"])),
                       key=lambda p: (p["created_at"], p["id"]))[-rules.POST_LIMIT:]
        key, lines, status = rules.summary(posts, saved)
        if status == "ok":
            saved.update(cache_key=key, summary=lines)
        return {"read_at": saved["read_at"], "post_count": len(posts), "summary": lines, "status": status,
                "conflicts": rules.conflicts(user, meetups.listing(user, classroom_id)["items"], saved["read_at"], calendar)}
