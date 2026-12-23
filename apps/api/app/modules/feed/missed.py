"""같은 보호자의 읽음·캐시 갱신은 행 잠금으로 순서를 지켜요. 요약 AI는 DB 연결을 돌려준 뒤에 불러요."""

import json

from sqlalchemy import text

from app.core import missed as rules
from app.core.db import transaction
from app.modules.documents import calendar
from app.modules.documents.ports import other_child_names
from app.modules.feed import feed


def listing(user, classroom_id, *, read=False):
    with transaction() as connection:
        feed.context(connection, user, "class", classroom_id)
        values = {"org": user.org_id, "class": classroom_id, "user": user.id}
        connection.execute(text("""
            INSERT INTO class_missed_reads(org_id,classroom_id,guardian_id) VALUES (:org,:class,:user)
            ON CONFLICT (classroom_id,guardian_id) DO NOTHING
        """), values)
        saved = connection.execute(text("""
            SELECT * FROM class_missed_reads WHERE org_id=:org AND classroom_id=:class AND guardian_id=:user
        """), values).mappings().one()
        if read:
            return {"read_at": connection.scalar(text("""
                UPDATE class_missed_reads SET read_at=clock_timestamp(),cache_key='',summary=NULL
                WHERE org_id=:org AND classroom_id=:class AND guardian_id=:user RETURNING read_at
            """), values)}
        posts = list(reversed(connection.execute(text("""
            SELECT id,body FROM feed_posts WHERE org_id=:org AND classroom_id=:class AND lane='class'
              AND status='published' AND deleted_at IS NULL AND (CAST(:since AS timestamptz) IS NULL OR created_at>:since)
            ORDER BY created_at DESC,id DESC LIMIT :limit
        """), values | {"since": saved["read_at"], "limit": rules.POST_LIMIT}).mappings().all()))
        names = other_child_names(connection, dict(org_id=user.org_id, child_id=None))
    key, lines, status = rules.summary(posts, saved, names)
    with transaction() as connection:
        feed.context(connection, user, "class", classroom_id)
        if status == "ok" and key != saved["cache_key"]:
            # 요약하는 사이 '읽음'을 눌렀으면 비운 요약을 옛 글로 다시 채우지 않아요.
            connection.execute(text("""
                UPDATE class_missed_reads SET cache_key=:key,summary=CAST(:summary AS jsonb)
                WHERE org_id=:org AND classroom_id=:class AND guardian_id=:user
                  AND read_at IS NOT DISTINCT FROM CAST(:since AS timestamptz)
            """), values | {"key": key, "summary": json.dumps(lines, ensure_ascii=False), "since": saved["read_at"]})
        meetups = [dict(m) for m in connection.execute(text("""
            SELECT * FROM class_meetups WHERE org_id=:org AND classroom_id=:class ORDER BY created_at DESC,id DESC
        """), values).mappings()]
        for meetup in meetups:
            meetup["slots"] = [dict(s) for s in connection.execute(text(
                "SELECT id,start_at,end_at FROM class_meetup_slots WHERE meetup_id=:id ORDER BY start_at,id"),
                {"id": meetup["id"]}).mappings()]
        return {"read_at": saved["read_at"], "post_count": len(posts), "summary": lines, "status": status,
                "conflicts": rules.conflicts(user, meetups, saved["read_at"], calendar)}
