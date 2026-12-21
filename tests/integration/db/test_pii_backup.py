"""실제 SQL 덤프·GPG·복원·삭제 재적용을 실행별 시험 DB에서 왕복한다."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from app.core.pii_fields import pii_text, event_write
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.mock import seed

ROOT = Path(__file__).resolve().parents[3]
DOCKER = r'''import json, os, shlex, subprocess, sys
args = sys.argv[1:]
with open(os.environ["CALL_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
if args[:1] == ["compose"]:
    if "config" in args:
        if "json" in args:
            print(json.dumps({"name": "pii-test", "volumes": {"media_data": {"name": "test-media"}},
                              "services": {"db": {"image": "test-tools", "environment": {
                                  "DB_BACKUP_URL": os.environ["DB_BACKUP_URL"]}}}}))
        sys.exit(0)
    if "exec" in args:
        command = args[args.index("db") + 1:]
    elif "ps" in args:
        print("api\nworker\nbeat")
        sys.exit(0)
    elif "stop" in args or "start" in args:
        sys.exit(0)
    elif "run" in args:
        command = [sys.executable, *args[args.index("api") + 1:]]
    else:
        raise AssertionError(args)
elif args[:2] == ["volume", "inspect"]:
    sys.exit(0)
elif args[:1] == ["run"]:
    index = args.index("--entrypoint")
    command = [args[index + 1], *args[index + 3:]]
    if command[0] == "tar":
        command[command.index("/media")] = os.environ["MEDIA_DIR"]
    else:
        command[-1] = command[-1].replace("/media", shlex.quote(os.environ["MEDIA_DIR"]))
else:
    raise AssertionError(args)
sys.exit(subprocess.run(command, check=False).returncode)
'''


def test_encrypted_scripts_restore_database_media_and_reapply_deletions(seeded_db, tmp_path):
    url = make_url(os.environ["TEST_DATABASE_URL"])
    assert url.port != 5432 and (url.database or "").startswith("t_"), "실행별 공용 시험 DB만 사용해요."
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir()
    docker.write_text(f"#!{sys.executable}\n" + DOCKER)
    docker.chmod(0o700)
    env_file = tmp_path / "server.env"
    env_file.write_text("# [TEST] no secrets\n")
    media = tmp_path / "media"
    media.mkdir()
    marker = "[TEST] 평문검사-백업-홍길동"
    photo = media / "virtual.jpg"
    photo.write_bytes(b"\xff\xd8" + marker.encode())
    backup_url = url.set(drivername="postgresql", username="yuchion_backup",
                         password=os.environ["DB_BACKUP_PASSWORD"]).render_as_string(hide_password=False)
    environment = {**os.environ, "PATH": f"{docker.parent}:{os.environ['PATH']}",
                   "PYTHONPATH": f"{ROOT / 'apps/api'}:{ROOT}", "CALL_LOG": str(tmp_path / "calls"),
                   "BACKUP_DIR": str(tmp_path / "backups"), "MEDIA_DIR": str(media),
                   "DB_BOOTSTRAP_URL": url.render_as_string(hide_password=False),
                   "DB_BACKUP_URL": backup_url, "POSTGRES_DB": url.database, "POSTGRES_USER": url.username,
                   "PGHOST": url.host, "PGPORT": str(url.port), "PGUSER": url.username,
                   "PGPASSWORD": url.password, "PGDATABASE": url.database}

    def run(script, *args, **extra):
        return subprocess.run(["bash", str(ROOT / "infra/backup" / script), *map(str, args)],
                              env={**environment, **extra}, capture_output=True, text=True, timeout=180)

    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE organizations SET name=:name WHERE id=:org"), {"name": marker, "org": seed.ORG})
        post = connection.scalar(pii_text("""INSERT INTO feed_posts(org_id,lane,author_id,body,status)
            VALUES (:org,'org',:author,:body,'published') RETURNING id""", writes={'body': 'feed_posts.body'}),
            {"org": seed.ORG, "author": seed.PARENT, "body": marker})
        connection.execute(text("UPDATE children SET profile_photo_path='profiles/virtual.jpg' WHERE id=:child"),
                           {"child": seed.CHILD})
    (media / "profiles").mkdir()
    photo = photo.rename(media / "profiles/virtual.jpg")
    invalid = run("backup.sh", env_file, DB_BACKUP_URL=url.set(drivername="postgresql").render_as_string(hide_password=False))
    assert invalid.returncode != 0 and "yuchion_backup" in invalid.stderr
    assert not list(Path(environment["BACKUP_DIR"]).glob("*.partial"))
    result = run("backup.sh", env_file)
    assert result.returncode == 0, result.stderr
    folder, = Path(environment["BACKUP_DIR"]).iterdir()
    assert folder.stat().st_mode & 0o777 == 0o700
    metadata = json.loads((folder / "meta.json").read_text())
    assert metadata["encryption"] == "gpg-aes256"
    assert set(metadata["sha256"]) == {"db.sql.gz.gpg", "media.tar.gz.gpg"}
    for name, checksum in metadata["sha256"].items():
        artifact = folder / name
        assert artifact.stat().st_mode & 0o777 == 0o600
        assert hashlib.sha256(artifact.read_bytes()).hexdigest() == checksum
        assert marker.encode() not in artifact.read_bytes()
        assert subprocess.run(["gunzip", "-c", str(artifact)], capture_output=True).returncode != 0
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE organizations SET name='[TEST] changed' WHERE id=:org"), {"org": seed.ORG})
        connection.execute(pii_text("UPDATE feed_posts SET deleted_at=now(),body=:body WHERE id=:id", writes={"body": "feed_posts.body"}, defaults={"body": "(지운 글)"}), {"id": post})
        # export가 실제로 푸는 이력 안에 표지를 넣어 암호문 부재 검사가 빈 검사가 되지 않게 한다.
        event_write(connection, """INSERT INTO events(org_id,actor_type,action,detail,secure_detail)
            VALUES (:org,'system','feed_post_deleted',CAST(:detail AS jsonb),:secure_detail)""",
            {"org": seed.ORG, "detail": json.dumps({"post_id": str(post), "reason": marker})})
    photo.write_bytes(b"[TEST] changed")
    (media / "later.jpg").write_bytes(b"[TEST] later")
    # 틀린 키와 체크섬을 다시 계산한 변조도 서비스 중지·DB 삭제 전에 거부한다.
    for attack, name in (("wrong-key", "db.sql.gz.gpg"), ("truncated", "db.sql.gz.gpg"),
                         ("tamper", "media.tar.gz.gpg")):
        original = (folder / name).read_bytes()
        if attack != "wrong-key":
            changed = original[:-12] if attack == "truncated" else original[:-1] + bytes([original[-1] ^ 1])
            (folder / name).write_bytes(changed)
            metadata["sha256"][name] = hashlib.sha256(changed).hexdigest()
            (folder / "meta.json").write_text(json.dumps(metadata))
        Path(environment["CALL_LOG"]).write_text("")
        result = run("restore.sh", folder, env_file, "--yes", SKIP_EXPORT="1",
                     BACKUP_KEY="[TEST] wrong-key-01234567890123456789" if attack == "wrong-key"
                     else environment["BACKUP_KEY"])
        assert result.returncode != 0
        calls = Path(environment["CALL_LOG"]).read_text()
        assert '"stop"' not in calls and "DROP DATABASE" not in calls
        with seeded_db.connect() as connection:
            assert connection.scalar(text("SELECT name FROM organizations WHERE id=:org"), {"org": seed.ORG}) == "[TEST] changed"
        (folder / name).write_bytes(original)
        metadata["sha256"][name] = hashlib.sha256(original).hexdigest()
        (folder / "meta.json").write_text(json.dumps(metadata))
    seeded_db.dispose()
    result = run("restore.sh", folder, env_file, "--yes")
    assert result.returncode == 0, result.stdout + result.stderr
    seeded_db.dispose()
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT name FROM organizations WHERE id=:org"), {"org": seed.ORG}) == marker
        assert connection.scalar(pii_text("SELECT body FROM feed_posts WHERE id=:id AND deleted_at IS NOT NULL", reads=("feed_posts.body",)),
                                 {"id": post}) == "(지운 글)"
    assert photo.read_bytes() == b"\xff\xd8" + marker.encode() and not (media / "later.jpg").exists()
    reapply, = folder.glob("reapply-*.json.gpg")
    assert reapply.stat().st_mode & 0o777 == 0o600
    assert str(post).encode() not in reapply.read_bytes()
    assert marker.encode() not in reapply.read_bytes()
    decrypted = subprocess.run(
        ["bash", "-c", "source infra/backup/common.sh; backup_crypt decrypt"],
        cwd=ROOT, env=environment, input=reapply.read_bytes(), capture_output=True, check=True).stdout
    exported = json.loads(decrypted)
    assert any(event["detail"].get("reason") == marker for event in exported["events"])
    assert str(post) in {item["id"] for item in exported["posts_deleted"]}
    # 복호화는 메모리에서만 하고 평문 JSON·중간 파일이 저장되지 않았는지 확인한다.
    assert set(p.name for p in folder.iterdir()) == {*metadata["sha256"], "meta.json", reapply.name}
    assert all(marker.encode() not in path.read_bytes() for path in folder.iterdir())
    assert not list(folder.glob("*.partial"))
    assert environment["BACKUP_KEY"] not in Path(environment["CALL_LOG"]).read_text()
    assert os.environ["DB_BACKUP_PASSWORD"] not in Path(environment["CALL_LOG"]).read_text()
    # 기존 암호문 재사용도 동일하며, 평문 재적용 파일은 파괴적 단계 전에 거부한다.
    reapply.chmod(0o644)
    result = run("restore.sh", folder, env_file, "--yes", REAPPLY_FILE=str(reapply))
    assert result.returncode == 0, result.stdout + result.stderr
    assert reapply.stat().st_mode & 0o777 == 0o600
    plaintext = tmp_path / "reapply-plain.json"
    plaintext.write_text("{}")
    Path(environment["CALL_LOG"]).write_text("")
    result = run("restore.sh", folder, env_file, "--yes", REAPPLY_FILE=str(plaintext))
    assert result.returncode != 0 and '"stop"' not in Path(environment["CALL_LOG"]).read_text()


@pytest.mark.parametrize("script", ["backup.sh", "restore.sh"])
@pytest.mark.parametrize("key", ["", "short", "[TEST] newline-01234567890123456789\nsecond-line"])
def test_missing_or_invalid_backup_key_stops_before_docker(tmp_path, script, key):
    result = subprocess.run(["bash", str(ROOT / "infra/backup" / script), str(tmp_path / "missing.env")],
                            env={**os.environ, "BACKUP_KEY": key}, capture_output=True, text=True)
    assert result.returncode != 0 and "BACKUP_KEY" in result.stderr
