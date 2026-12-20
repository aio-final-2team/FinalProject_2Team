"""퇴소 365일 뒤 원 기록을 지워요. 명령줄에서는 --apply를 붙여야 실행해요."""

from app.core.pii_fields import event_query, event_write
from app.core.startup_errors import uuid_argument

import argparse
import json
import logging
from datetime import timedelta

from sqlalchemy import text

from app.core.constants import CHILD_RECORD_KEEP_DAYS
from app.core.db import transaction
from app.core.log_policy import row_counts
from app.maintenance import withdraw_child
from app.modules.photos.class_photos import lock_org

log = logging.getLogger(__name__)
KEEP = timedelta(days=CHILD_RECORD_KEEP_DAYS)


def due(connection, now):
    return list(connection.scalars(text("""
        SELECT id FROM children WHERE withdrawn_at<=:cutoff ORDER BY withdrawn_at,id
    """), {"cutoff": now - KEEP}))


def targets(connection, child_id, lock=False):
    key = {"child": child_id}
    org = connection.scalar(text("SELECT org_id FROM children WHERE id=:child"), key)
    if org is None:
        return None
    key["org"] = org
    if lock:
        lock_org(connection, org)
        # 목록을 뽑은 뒤 다른 점검이 먼저 지웠을 수 있어요. 잠금 안에서 기한도 다시 봐요.
        if not connection.scalar(text("""SELECT id FROM children WHERE id=:child AND org_id=:org
                AND withdrawn_at<=now()-:keep FOR UPDATE"""), {**key, "keep": KEEP}):
            return None
    for table, condition in (
        ("daily_notes", "child_id=:child"),
        ("requests", "child_id=:child OR source_note_id=ANY(:daily_notes)"),
        ("agent_dispatch", "child_id=:child OR followup_request_id=ANY(:requests)"),
        ("cards", "request_id=ANY(:requests)"),
        ("consultation_bookings", "request_id=ANY(:requests)"),
    ):
        key[table] = list(connection.scalars(text(
            f"SELECT id FROM {table} WHERE org_id=:org AND ({condition})" + (" FOR UPDATE" if lock else "")), key))
    photos = [photo for detail in connection.scalars(event_query("""SELECT
        jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
        WHERE org_id=:org AND action='photo_scope_changed' AND detail->>'withdrawn'='true'
          AND detail->>'child_id'=CAST(:child AS text)"""), key)
        for photo in detail.get('solo_class_photo_ids', [])]
    photos = list(connection.scalars(text("SELECT id FROM class_photos WHERE org_id=:org AND id=ANY(CAST(:photos AS uuid[]))" +
                                         (" FOR UPDATE" if lock else "")), dict(key, photos=photos)))
    # 알림장 저장이 사진을 FOR SHARE로 잠가요. 위 잠금을 얻은 뒤 새로 참조를 확인해요.
    key["class_photos"] = list(connection.scalars(text("""
        SELECT p.id FROM class_photos p WHERE p.org_id=:org AND p.id=ANY(:photos)
          AND NOT EXISTS (SELECT 1 FROM class_photo_faces f LEFT JOIN face_gallery g
                          ON g.org_id=f.org_id AND g.source_face_id=f.id
                          WHERE f.org_id=:org AND f.photo_id=p.id AND (f.child_id IS NOT NULL OR g.id IS NOT NULL))
          AND NOT EXISTS (SELECT 1 FROM daily_note_inputs i, jsonb_array_elements(i.activity_items) a
                          WHERE i.org_id=:org AND (a->>'cover_photo_id'=p.id::text OR (a->'photo_ids') ? p.id::text))
    """), {**key, "photos": photos}))
    return key


# 미리보기와 실행에 같은 조건을 써요. 카드와 함께 지워지는 두 표는 줄 수만 세요.
CASCADE = ("card_evidence", "consultation_slots")
ROWS = {
    "ai_eval_scores": "child_id=:child OR ai_run_id IN (SELECT id FROM ai_runs WHERE org_id=:org AND child_id=:child)",
    "ai_runs": "child_id=:child",
    "daily_note_sent_versions": "note_id=ANY(:daily_notes)",
    "agent_holds": "dispatch_id=ANY(:agent_dispatch)",
    # 반 단위 배정에서는 퇴소한 아이의 검토만 지워요.
    "agent_reviews": "child_id=:child OR dispatch_id=ANY(:agent_dispatch)",
    "event_checks": "dispatch_id=ANY(:agent_dispatch)",
    "agent_dispatch": "id=ANY(:agent_dispatch)",
    "memories": "source_card_id=ANY(:cards) OR child_id=:child",
    "notifications": "request_id=ANY(:requests) OR card_id=ANY(:cards) OR "
                     "(subject_type='daily_note' AND subject_id=ANY(:daily_notes))",
    "approvals": "card_id=ANY(:cards)",
    "consultation_notes": "booking_id=ANY(:consultation_bookings)",
    "consultation_bookings": "id=ANY(:consultation_bookings)",
    "request_messages": "request_id=ANY(:requests)",
    "card_evidence": "card_id=ANY(:cards)",
    "consultation_slots": "card_id=ANY(:cards)",
    "cards": "id=ANY(:cards)",
    "requests": "id=ANY(:requests)",
    "daily_notes": "id=ANY(:daily_notes)",
    **dict.fromkeys(("daily_records", "feed_photo_children", "face_gallery", "growth_videos",
                     "bus_stop_children", "bus_run_alerts", "join_requests", "invites", "child_guardians"), "child_id=:child"),
    "class_photo_faces": "photo_id=ANY(:class_photos)",
    "class_photos": "id=ANY(:class_photos)",
    "children": "id=:child",
}
FILES = {"consultation_notes": "audio_path", "class_photos": "storage_path",
         "growth_videos": "storage_path", "children": "profile_photo_path"}


def plan(connection, child_id):
    key = targets(connection, child_id)
    if key is None:
        return None
    return {table: connection.scalar(text(f"SELECT count(*) FROM {table} WHERE org_id=:org AND ({condition})"), key)
            for table, condition in ROWS.items()}


def run(connection, child_id):
    """잠근 아이 한 명만 처리해요. 다른 점검이 먼저 처리했으면 None을 돌려줘요."""
    key = targets(connection, child_id, lock=True)
    if key is None:
        return None
    connection.execute(text("""UPDATE requests SET previous_request_id=NULL WHERE org_id=:org
        AND previous_request_id=ANY(:requests) AND NOT id=ANY(:requests)"""), key)
    for field, ids in (("request_id", "requests"), ("card_id", "cards"), ("daily_note_id", "daily_notes")):
        connection.execute(text(f"UPDATE events SET {field}=NULL WHERE org_id=:org AND {field}=ANY(:{ids})"), key)
    connection.execute(text("""UPDATE saved_answers SET source_card_id=NULL
        WHERE org_id=:org AND source_card_id=ANY(:cards)"""), key)

    sources = {t: f"{t} WHERE org_id=:org AND ({where})" for t, where in ROWS.items()}
    counts = row_counts(connection, sources, key)
    deleted, names = {}, []
    for table, condition in ROWS.items():
        where = f"FROM {table} WHERE org_id=:org AND ({condition})"
        if table in CASCADE:
            deleted[table] = connection.scalar(text(f"SELECT count(*) {where}"), key)
            continue
        if table == "face_gallery":
            deleted[table] = withdraw_child.clear_faces(connection, child_id, key["org"])
        elif table in FILES:
            paths = list(connection.scalars(text(f"DELETE {where} RETURNING {FILES[table]}"), key))
            deleted[table] = len(paths)
            names.extend(p for p in paths if p)
        else:
            deleted[table] = connection.execute(text(f"DELETE {where}"), key).rowcount
        if table == "daily_notes":
            connection.execute(text("""
                UPDATE daily_note_inputs SET child_memos=coalesce((
                    SELECT jsonb_agg(m ORDER BY n) FROM jsonb_array_elements(child_memos) WITH ORDINALITY AS a(m,n)
                    WHERE m->>'child_id' IS DISTINCT FROM CAST(:child AS text)), '[]')
                WHERE org_id=:org AND child_memos @> jsonb_build_array(jsonb_build_object('child_id',CAST(:child AS text)))
            """), key)
    event_write(connection, """INSERT INTO events(org_id,actor_type,action,detail,secure_detail)
        VALUES (:org,'system','child_records_purged',CAST(:detail AS jsonb),:secure_detail)""",
        {"org": key["org"], "detail": json.dumps({"child_id": str(child_id), "deleted": deleted,
            "due": counts, "remaining": row_counts(connection, sources, key)})})
    return names


def purge_due(child_id=None):
    with transaction() as connection:
        children = due(connection, connection.scalar(text("SELECT now()")))
    count = 0
    for child in children:
        if child_id is not None and child != child_id:
            continue
        try:
            with transaction() as connection:
                names = run(connection, child)
            if names is not None:
                withdraw_child.remove_files(names)
                count += 1
        except Exception as error:
            log.error("퇴소 기록 삭제 실패 child_id=%s error_type=%s", child, type(error).__name__, exc_info=(type(error), None, None))
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("child_id", nargs="?", type=uuid_argument)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    with transaction() as connection:
        children = due(connection, connection.scalar(text("SELECT now()")))
        if args.child_id is not None:
            if args.child_id not in children:
                parser.error("해당 아이가 없거나 퇴소 뒤 보관 기간이 지나지 않았어요.")
            children = [args.child_id]
        if not args.apply:
            counts, files = {}, 0
            for child in children:
                key = targets(connection, child)
                for table, count in (plan(connection, child) or {}).items():
                    counts[table] = counts.get(table, 0) + count
                if key:
                    for table, column in FILES.items():
                        files += connection.scalar(text(f"SELECT count({column}) FROM {table} WHERE org_id=:org AND ({ROWS[table]})"), key)
            print(json.dumps({"targets": len(children), "counts": counts, "files": files}))
            return
    count = purge_due(args.child_id)
    print(f"{count}명 기록을 지웠어요.")
    if count < len(children):
        parser.exit(1, "처리하지 못한 대상이 있어요. 이력과 로그를 확인해 주세요.\n")


if __name__ == "__main__":
    main()
