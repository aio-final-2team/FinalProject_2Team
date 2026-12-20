"""백업 뒤에 지우거나 좁힌 것(지운 글·댓글·기억·관찰 기록, 퇴소, 탈퇴, 원 삭제)을 복원한 DB에 다시 적용한다.

export: 복원하기 전, 지금 DB에서 백업 시각 뒤의 변경을 JSON으로 뽑는다.
apply: 복원한 DB에 그 JSON을 적용한다. 두 번 돌려도 결과가 같다. 파일은 지우지 않으니 다음에 media_sweep을 돌린다.
"""

from app.core.pii_fields import event_query, event_write, pii_json, pii_text
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.core.db import transaction
from app.core.feed import ERASED
from app.maintenance import withdraw_child
from app.maintenance.reapply_schema import FEED_ACTIONS, validate

# 이력 시각은 트랜잭션 시작 시각이다. 백업 직전에 시작해 덤프 뒤에 커밋된 변경도 잡도록 앞을 넉넉히 본다.
MARGIN = timedelta(minutes=10)


def rows(connection, sql, **params):
    return [dict(r) for r in connection.execute(text(sql), params).mappings()]


def export(connection, since):
    start = since - MARGIN
    events = [dict(row) for row in connection.execute(event_query("""
        SELECT id,org_id,actor_type,actor_id,agent_name,action,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail,created_at FROM events
        WHERE created_at > :start AND action = ANY(:actions) ORDER BY id
    """), dict(start=start, actions=list(FEED_ACTIONS))).mappings()]
    return {
        "version": 1,
        "since": since.isoformat(), "exported_at": datetime.now(timezone.utc).isoformat(),
        "posts_deleted": rows(connection, "SELECT id,org_id,deleted_at FROM feed_posts WHERE deleted_at > :start "
                                          "ORDER BY deleted_at,id", start=start),
        "posts_hidden": [{"id": e["detail"]["post_id"], "org_id": e["org_id"]}
                         for e in events if e["action"] == "feed_post_hidden"],
        "memories_deleted": rows(connection, "SELECT id,org_id,deleted_at FROM memories WHERE deleted_at > :start "
                                             "ORDER BY id", start=start),
        "comments_deleted": rows(connection, "SELECT id,org_id,deleted_at FROM feed_comments WHERE deleted_at > :start "
                                             "ORDER BY id", start=start),
        "records_deleted": rows(connection, "SELECT id,org_id,deleted_at FROM daily_records WHERE deleted_at > :start "
                                            "ORDER BY id", start=start),
        "accounts_withdrawn": rows(connection, "SELECT id,deleted_at FROM accounts WHERE deleted_at > :start "
                                               "ORDER BY deleted_at,id", start=start),
        "orgs_purged": rows(connection, "SELECT org_id,purged_at,counts FROM purged_orgs "
                                        "WHERE purged_at > :start ORDER BY org_id", start=start),
        "withdrawn_children": [{"child_id": e["detail"]["child_id"], "org_id": e["org_id"], "at": e["created_at"]}
                               for e in events if e["action"] == "photo_scope_changed" and e["detail"].get("withdrawn")],
        "events": [{k: v for k, v in e.items() if k != "id"} for e in events],
    }


def _jsonb_equal(left, right):
    """JSONB처럼 객체 순서는 무시하고 bool은 숫자와 구별해요."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_jsonb_equal(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_jsonb_equal(a, b) for a, b in zip(left, right))
    return left == right


def apply(connection, data):
    validate(data)
    revisions = connection.scalars(text("SELECT version_num FROM alembic_version")).all()
    if len(revisions) != 1 or not revisions[0].isdigit() or int(revisions[0]) < 53:
        raise RuntimeError("복원 재적용 전에 0053 이상으로 마이그레이션해 주세요")
    from app.maintenance.purge_org import delete_in
    from app.modules.accounts.accounts import withdraw_in
    from app.modules.feed.feed import erase
    from app.modules.photos.class_photos import lock_org
    from db.seeds.qa_orgs import signup_accounts
    count = {}

    def run(name, sql, items):
        count[name] = sum(connection.execute(text(sql) if isinstance(sql, str) else sql, item).rowcount for item in items)

    # 지운 글은 지운 시각만 되돌리지 않고 글 내용·댓글·사진 행·얼굴 자료까지 다시 지워요.
    count["posts_deleted"] = 0
    for item in data["posts_deleted"]:
        alive = connection.scalar(text("SELECT deleted_at IS NULL FROM feed_posts WHERE id=:id AND org_id=:org_id"), item)
        if alive is not None:
            erase(connection, item["org_id"], item["id"], item["deleted_at"])
            count["posts_deleted"] += alive
    run("posts_hidden", "UPDATE feed_posts SET status='hidden' WHERE id=:id AND org_id=:org_id AND status<>'hidden'",
        data["posts_hidden"])
    # 퇴소는 같은 작업을 이력 없이 다시 돌린다. 이력은 아래에서 원래 행을 그대로 넣는다.
    count["withdrawn_children"] = 0
    # 예전에 내보낸 JSON도 원래 이력 시각으로 복원해요.
    times = {}
    for event in data["events"]:
        if event["action"] == "photo_scope_changed" and event["detail"].get("withdrawn"):
            child = event["detail"]["child_id"]
            times[child] = min(times.get(child, event["created_at"]), event["created_at"])
    for item in data["withdrawn_children"]:
        at = times.get(item["child_id"], item.get("at"))
        todo, _ = withdraw_child.run(connection, item["child_id"], record=False, at=at)
        count["withdrawn_children"] += todo is not None and withdraw_child.pending(todo)
    run("memories_deleted", pii_json("UPDATE memories SET deleted_at=:deleted_at,content=:empty,structured='{}'::jsonb "
                            "WHERE id=:id AND org_id=:org_id AND deleted_at IS NULL", writes={"empty": "memories.content"}, defaults={"empty": ""}), data["memories_deleted"])
    # 아래 셋은 예전에 뽑은 JSON에는 없어요.
    run("comments_deleted", pii_text("UPDATE feed_comments SET deleted_at=:deleted_at,body=:gone "
                            "WHERE id=:id AND org_id=:org_id AND deleted_at IS NULL", writes={"gone": "feed_comments.body"}),
        [{**item, "gone": ERASED} for item in data.get("comments_deleted", [])])
    run("records_deleted", pii_text("UPDATE daily_records SET deleted_at=:deleted_at,body=:empty "
                           "WHERE id=:id AND org_id=:org_id AND deleted_at IS NULL",
                           writes={"empty": "daily_records.body"}, defaults={"empty": ""}), data.get("records_deleted", []))
    # 탈퇴는 같은 작업을 본인 확인 없이 다시 돌려요. 남은 파일은 media_sweep이 정리해요.
    count["accounts_withdrawn"] = 0
    for item in data.get("accounts_withdrawn", []):
        if connection.scalar(text("SELECT deleted_at IS NULL FROM accounts WHERE id=:id"), item):
            withdraw_in(connection, item["id"], check=False)
            count["accounts_withdrawn"] += 1
    # 같은 시각·내용의 이력이 있으면 넣지 않는다. 복원한 DB에 없는 사용자의 이력은 FK 때문에 건너뛴다.
    count['events'] = 0
    for item in data['events']:
        params = dict(item, detail=json.dumps(item['detail']))
        existing = connection.scalars(event_query("""SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail
            FROM events WHERE org_id=:org_id AND action=:action AND created_at=:created_at"""), params)
        if any(_jsonb_equal(detail, item['detail']) for detail in existing):
            continue
        count['events'] += event_write(connection, """INSERT INTO events(org_id,actor_type,actor_id,agent_name,action,detail,secure_detail,created_at)
            SELECT :org_id,:actor_type,:actor_id,:agent_name,:action,CAST(:detail AS jsonb),:secure_detail,:created_at
            WHERE CAST(:actor_id AS uuid) IS NULL OR EXISTS (SELECT 1 FROM users WHERE id=:actor_id AND org_id=:org_id)""", params).rowcount
    count["orgs_purged"] = 0
    for item in data.get("orgs_purged", []):
        org = item["org_id"]
        lock_org(connection, org)
        if connection.scalar(text("SELECT id FROM organizations WHERE id=:org_id FOR UPDATE"), item):
            delete_in(connection, org, signup_accounts(connection, org))
            count["orgs_purged"] += 1
        # 복원한 시점에 원이 없어도 다음 복원에 쓸 최초 삭제 이력은 남겨요.
        connection.execute(text("""INSERT INTO purged_orgs(org_id,purged_at,counts)
            VALUES (:org_id,:purged_at,CAST(:counts AS jsonb)) ON CONFLICT (org_id) DO NOTHING"""),
            {**item, "counts": json.dumps(item["counts"])})
    return count


def parse_since(value):
    since = datetime.fromisoformat(value)
    if since.tzinfo is None:
        raise argparse.ArgumentTypeError("시간대가 있는 시각을 넣어 주세요. 예: 2026-11-23T05:00:00Z")
    return since


def main(argv=None):
    parser = argparse.ArgumentParser(description="복원 뒤 다시 적용")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("export", help="지금 DB에서 백업 뒤 변경을 JSON으로 뽑아요").add_argument(
        "--since", type=parse_since, required=True, help="백업 meta.json의 created_at")
    commands.add_parser("apply", help="복원한 DB에 JSON을 적용해요").add_argument("file", help="JSON 파일, -는 표준 입력")
    args = parser.parse_args(argv)
    if args.command == "export":
        with transaction() as connection:
            connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            json.dump(export(connection, args.since), sys.stdout, ensure_ascii=False, indent=1, default=str)
        print()
        return
    source = sys.stdin if args.file == "-" else open(args.file, encoding="utf-8")
    with source, transaction() as connection:
        print(json.dumps(apply(connection, json.load(source)), ensure_ascii=False))


if __name__ == "__main__":
    main()
