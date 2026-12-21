"""백업 뒤에 지운 글·댓글·기억·관찰 기록, 퇴소, 탈퇴가 덤프 복원으로 되살아나고, after_restore로 다시 닫히는지 본다."""

import json
import gzip
import io
import os
import tarfile
import subprocess
from dataclasses import replace
from pathlib import Path

from db.seeds.pii import seed_text
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.field_crypto import encrypt
from app.core.pii_fields import read_value, write_row
from app import backend
from app.core import media, users
from app.core.auth import issue_token
from app.maintenance import after_restore, withdraw_child
from app.modules.accounts import accounts as db_accounts
from app.modules.daily_records import records as db_records
from app.modules.memories import memories as db_memories
from app.mock import seed
from app.modules.feed import feed as db_feed

BASE = "/api/v1"
NOEUL, NOEUL_PHOTO = seed.demo_id("503"), seed.demo_id("f01")   # 백업 뒤에 퇴소하는 아이와 그 아이만 찍힌 사진
ROOT = Path(__file__).resolve().parents[3]


def crypt(data, mode):
    return subprocess.run(["bash", "-c", 'source infra/backup/common.sh; backup_crypt "$1"', "bash", mode],
                          cwd=ROOT, input=data, capture_output=True, check=True).stdout


def psql(container, *args, **kwargs):
    env = os.environ.copy()
    if container:
        command = ["docker", "exec", "-i", container, *args]
    else:
        url = make_url(os.environ["TEST_DATABASE_URL"])
        assert url.port != 5432 and (url.database or "").startswith("t_"), "실행별 시험 DB만 복원해요."
        env.update(PGHOST=url.host, PGPORT=str(url.port), PGUSER=url.username, PGPASSWORD=url.password)
        command = [url.database if arg == "yuchion_test" else arg for arg in args]
    return subprocess.run(command, env=env, text=True, capture_output=True, check=True, **kwargs).stdout


def state(engine, post_id, memory_id, extra=None):
    with engine.connect() as connection:
        def one(sql, **values):
            return connection.scalar(text(sql), values)

        more = {} if extra is None else {
            # 지운 글은 글 내용·사진 행·얼굴 행까지 없어져야 한다.
            "post_body": read_value(one("SELECT body FROM feed_posts WHERE id=:id", id=post_id), "feed_posts.body"),
            "post_photos": one("SELECT count(*) FROM feed_photos WHERE post_id=:id", id=post_id),
            "comment": read_value(one("SELECT body FROM feed_comments WHERE id=:id", id=extra["comment"]), "feed_comments.body"),
            "record": read_value(one("SELECT body FROM daily_records WHERE id=:id", id=extra["record"]), "daily_records.body"),
            "account_phone": read_value(one("SELECT phone FROM accounts WHERE id=:id", id=extra["account"]), "accounts.phone"),
            "account_memory": read_value(one("SELECT content FROM memories WHERE id=:id", id=extra["account_memory"]), "memories.content"),
            "account_rules": one("SELECT count(*) FROM memory_rules WHERE owner_id=:id", id=seed.TEACHER_AIDE),
        }
        return more | {
            "post_deleted": connection.scalar(text("SELECT deleted_at IS NOT NULL FROM feed_posts WHERE id=:id"),
                                              {"id": post_id}),
            "memory": connection.scalar(seed_text(connection, "SELECT content FROM memories WHERE id=:id", reads=('memories.content',)), {"id": memory_id}),
            "noeul_guardians": connection.scalar(text("SELECT count(*) FROM child_guardians WHERE child_id=:id"),
                                                 {"id": NOEUL}),
            "noeul_photo": connection.scalar(text("SELECT count(*) FROM feed_photos WHERE id=:id"), {"id": NOEUL_PHOTO}),
            # 복원 뒤 다시 넣는 건 글·사진 이력(FEED_ACTIONS)뿐이다. 백업 뒤 요청이 남긴 서비스 기록(기억 삭제·알림 미룸 등)은
            # 덤프에 없으니 되살리지 않으므로, 같아야 하는 이력만 센다.
            "events": connection.scalar(text("SELECT count(*) FROM events WHERE action = ANY(:actions)"),
                                        {"actions": list(after_restore.FEED_ACTIONS)}),
        }


def test_dump_restore_revives_later_deletions_until_after_restore_applies_them(db_client, seeded_db, monkeypatch,
                                                                                 tmp_path):
    container = os.getenv("TEST_DB_CONTAINER")
    media_dir = tmp_path / "media"
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(media_dir)))
    monkeypatch.setattr(backend, "feed", db_feed)
    # 공용 HTTP 시험은 mock 기동이므로 이 시험의 DB 자료를 읽는 영역만 명시한다.
    monkeypatch.setattr(backend, "memories", db_memories)
    monkeypatch.setattr(backend, "daily_records", db_records)
    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    teacher = {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}
    response = db_client.post(f"{BASE}/classrooms/{seed.CLASS_STAR}/posts", headers=parent,
                              files=[("files", ("virtual.png", seed.feed_png(), "image/png"))],
                              data={"body": "[TEST] 지울 글", "child_ids": "[[]]"})
    post = response.json()["post"]
    with seeded_db.begin() as connection:
        memory = connection.scalar(seed_text(connection, """
            INSERT INTO memories(org_id,owner_id,kind,content) VALUES (:org,:owner,'tone',:_pii_content) RETURNING id
        """, writes={'_pii_content': 'memories.content'}, defaults={'_pii_content': '[TEST] 지울 기억'}), {"org": seed.ORG, "owner": seed.TEACHER})
        # 백업 뒤에 지울 것들: 남는 글의 댓글, 관찰 기록, 탈퇴할 계정과 그 사람의 기억.
        kept_post = connection.scalar(seed_text(connection, """INSERT INTO feed_posts(org_id,lane,author_id,body,status)
            VALUES (:org,'org',:author,:_pii_body,'published') RETURNING id""", writes={'_pii_body': 'feed_posts.body'}, defaults={'_pii_body': '[TEST] 남는 글'}), {"org": seed.ORG, "author": seed.PARENT})
        extra = {"comment": connection.scalar(seed_text(connection, """INSERT INTO feed_comments(org_id,post_id,author_id,body)
            VALUES (:org,:post,:author,:_pii_body) RETURNING id""", writes={'_pii_body': 'feed_comments.body'}, defaults={'_pii_body': '[TEST] 지울 댓글'}),
            {"org": seed.ORG, "post": kept_post, "author": seed.PARENT})}
        extra["record"] = connection.scalar(seed_text(connection, """INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:class,:child,current_date,:_pii_body,:author) RETURNING id""", writes={'_pii_body': 'daily_records.body'}, defaults={'_pii_body': '[TEST] 지울 관찰 기록'}),
            {"org": seed.ORG, "class": seed.CLASS_STAR, "child": seed.CHILD, "author": seed.TEACHER})
        extra["account"] = connection.scalar(text("""INSERT INTO accounts(phone,phone_index,phone_verified_at,display_name,kakao_id,kakao_id_index)
            VALUES (:phone,:phone_index,now(),:_pii_name,:kakao_id,:kakao_id_index) RETURNING id"""), {'_pii_name': encrypt('[TEST] 탈퇴할 사람', field='accounts.display_name'), **write_row({'phone': '01099990001', 'kakao_id': '[TEST] restore'}, 'accounts')})
        connection.execute(text("UPDATE users SET account_id=:account WHERE id=:user"),
                           {"account": extra["account"], "user": seed.TEACHER_AIDE})
        extra["account_memory"] = connection.scalar(seed_text(connection, """
            INSERT INTO memories(org_id,owner_id,kind,content) VALUES (:org,:owner,'tone',:_pii_content) RETURNING id
        """, writes={'_pii_content': 'memories.content'}, defaults={'_pii_content': '[TEST] 탈퇴하면 지울 기억'}), {"org": seed.ORG, "owner": seed.TEACHER_AIDE})
        since = connection.scalar(text("SELECT now()"))
    dump = psql(container, "pg_dump", "-U", "yuchion", "-d", "yuchion_test")
    dump_file = tmp_path / "db.sql.gz.gpg"
    dump_file.write_bytes(crypt(gzip.compress(dump.encode()), "encrypt"))
    # DB와 함께 사진도 백업한다. 복원 뒤 파일이 실제로 있어도 API가 다시 막아야 한다.
    archive = tmp_path / "media.tar.gz.gpg"
    archive_data = io.BytesIO()
    with tarfile.open(fileobj=archive_data, mode="w:gz") as backup:
        backup.add(media_dir, arcname=".")
    archive.write_bytes(crypt(archive_data.getvalue(), "encrypt"))
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"created_at": since.isoformat()}))
    backed_up = state(seeded_db, post["id"], memory, extra)

    # 백업 뒤에 글과 기억을 지우고, 노을이를 퇴소 처리한다.
    assert db_client.delete(f"{BASE}/posts/{post['id']}", headers=parent).status_code == 204
    assert db_client.delete(f"{BASE}/memories/{memory}", headers=teacher).status_code == 204
    withdraw_child.withdraw(NOEUL, apply=True)
    assert db_client.delete(f"{BASE}/comments/{extra['comment']}", headers=parent).status_code == 204
    assert db_client.delete(f"{BASE}/records/{extra['record']}", headers=teacher).status_code == 204
    db_accounts.withdraw(extra["account"])
    closed = state(seeded_db, post["id"], memory, extra)
    assert (closed["post_body"], closed["post_photos"], closed["comment"]) == ("(지운 글)", 0, "(지운 글)")
    assert (closed["record"], closed["account_phone"], closed["account_memory"]) == ("", None, "")
    with seeded_db.connect() as connection:
        # 실제 절차처럼 JSON 파일을 거친 값으로 적용한다.
        since = after_restore.parse_since(json.loads(meta.read_text())["created_at"])
        exported = json.loads(json.dumps(after_restore.export(connection, since), default=str))
    reapply_file = tmp_path / "reapply.json.gpg"
    reapply_file.write_bytes(crypt(json.dumps(exported).encode(), "encrypt"))
    reapply_file.chmod(0o600)
    assert [p["id"] for p in exported["posts_deleted"]] == [post["id"]]
    assert sorted(m["id"] for m in exported["memories_deleted"]) == sorted([memory, extra["account_memory"]])
    assert [c["child_id"] for c in exported["withdrawn_children"]] == [str(NOEUL)]
    assert [c["id"] for c in exported["comments_deleted"]] == [str(extra["comment"])]
    assert [r["id"] for r in exported["records_deleted"]] == [str(extra["record"])]
    assert [a["id"] for a in exported["accounts_withdrawn"]] == [str(extra["account"])]

    seeded_db.dispose()
    psql(container, "psql", "-v", "ON_ERROR_STOP=1", "-U", "yuchion", "-d", "yuchion_test",
         "-c", "DROP SCHEMA support CASCADE; DROP SCHEMA pii_admin CASCADE; DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    psql(container, "psql", "-v", "ON_ERROR_STOP=1", "-U", "yuchion", "-d", "yuchion_test",
         input=gzip.decompress(crypt(dump_file.read_bytes(), "decrypt")).decode())
    seeded_db.dispose()
    with tarfile.open(fileobj=io.BytesIO(crypt(archive.read_bytes(), "decrypt"))) as backup:
        backup.extractall(media_dir, filter="data")
    exported = json.loads(crypt(reapply_file.read_bytes(), "decrypt"))
    # 복원하면 글·사진 파일·기억·보호자 연결이 다시 살아난다.
    assert state(seeded_db, post["id"], memory, extra) == backed_up
    assert db_client.get(f"{BASE}/posts/{post['id']}", headers=parent).json()["post"]["body"] == "[TEST] 지울 글"
    assert db_client.get(post["photos"][0]["file_url"], headers=parent).status_code == 200

    with seeded_db.begin() as connection:
        first = after_restore.apply(connection, exported)
    # 탈퇴한 사람의 기억은 탈퇴를 다시 돌릴 때 지워지니, 기억 건수는 직접 지운 1건만이다.
    assert first == {"posts_deleted": 1, "posts_hidden": 0, "withdrawn_children": 1, "memories_deleted": 2,
                     "comments_deleted": 1, "records_deleted": 1, "accounts_withdrawn": 1, "events": 3, "orgs_purged": 0}
    # 글 삭제·퇴소 이력을 되돌려 넣고 댓글·관찰 기록·탈퇴까지 다시 지워 복원 전과 같아진다.
    assert state(seeded_db, post["id"], memory, extra) == closed
    assert db_client.get(f"{BASE}/posts/{post['id']}", headers=parent).status_code == 404
    assert post["id"] not in {p["id"] for p in db_client.get(
        f"{BASE}/classrooms/{seed.CLASS_STAR}/posts", headers=parent).json()["items"]}
    assert post["photos"][0]["id"] not in {p["id"] for p in db_client.get(
        f"{BASE}/classrooms/{seed.CLASS_STAR}/albums", headers=parent).json()["items"]}
    assert db_client.get(post["photos"][0]["file_url"], headers=parent).status_code == 404
    assert memory not in {m["id"] for m in db_client.get(f"{BASE}/memories", headers=teacher).json()["items"]}
    # 지워진 사진을 열어 본 기록(없는 사진 조회)이 위에서 한 줄 늘었으니, 두 번째 적용은 직전 상태와 견준다.
    before_again = state(seeded_db, post["id"], memory, extra)
    with seeded_db.begin() as connection:
        again = after_restore.apply(connection, exported)
    assert set(again.values()) == {0} and state(seeded_db, post["id"], memory, extra) == before_again
