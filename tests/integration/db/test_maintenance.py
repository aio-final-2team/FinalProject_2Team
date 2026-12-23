"""고아 사진 정리와 퇴소 관리 작업이 고를 것만 고르고, 시키기 전에는 아무것도 바꾸지 않는지 본다."""

import logging
import os
import time
from dataclasses import replace

import pytest
from sqlalchemy import text

from app import backend
from app.core import media, users
from app.core.auth import issue_token
from app.maintenance import media_sweep, withdraw_child
from app.mock import seed
from app.modules.feed import feed as db_feed

BASE = "/api/v1"
SOLO, SHARED = seed.demo_id("f02"), seed.demo_id("f04")   # 하늘이만 / 하늘이와 노을이가 함께 찍힌 시드 사진


@pytest.fixture
def media_root(monkeypatch, tmp_path):
    root = tmp_path / "media"
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(root)))
    monkeypatch.setattr(backend, "feed", db_feed)
    return root


def auth(user_id):
    return {"Authorization": "Bearer " + issue_token(users.get_user(user_id))}


def old(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (1, 1))
    return path


def snapshot(engine):
    with engine.connect() as connection:
        return [connection.execute(text(sql)).all() for sql in (
            "SELECT child_id,user_id FROM child_guardians ORDER BY 1,2",
            "SELECT id,profile_photo_path,withdrawn_at FROM children ORDER BY id",
            "SELECT photo_id,child_id FROM feed_photo_children ORDER BY 1,2",
            "SELECT id,content,deleted_at FROM memories ORDER BY id",
            "SELECT count(*) FROM events",
        )]


def test_signup_lifecycle_withdrawal_failure_rolls_back_all_membership_changes(seeded_db, monkeypatch):
    from app.modules.accounts import accounts
    account = accounts.create_account("01033330000", "[가상] 되돌리기 가입자", None, "[TEST] kakao-rollback")
    accounts.start_phone(account.phone)
    with seeded_db.begin() as connection:
        user = connection.scalar(text("""INSERT INTO users(org_id,role,display_name,account_id)
            VALUES (:org,'parent','[가상] 보호자',:account) RETURNING id"""), {"org": seed.ORG, "account": account.id})
        connection.execute(text("INSERT INTO child_guardians(child_id,org_id,user_id,relation) VALUES (:child,:org,:user,'mother')"),
                           {"child": seed.CHILD, "org": seed.ORG, "user": user})
    before = snapshot(seeded_db)
    def fail(*args, **kwargs):
        raise RuntimeError("[TEST] 탈퇴 이력 저장 실패")
    monkeypatch.setattr(db_feed, "record", fail)
    with pytest.raises(RuntimeError, match="탈퇴 이력 저장 실패"):
        accounts.withdraw(account.id)
    assert accounts.get_account(account.id) == account and users.get_user(user).is_active
    assert snapshot(seeded_db) == before
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM phone_verifications WHERE phone=:phone"), {"phone": account.phone}) == 1


def test_sweep_lists_only_orphans_and_deletes_them_only_with_apply(media_root, seeded_db, tmp_path):
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE feed_posts SET deleted_at=now() WHERE id=:id"), {"id": seed.demo_id("e04")})
    for path in media_root.glob("*.jpg"):
        os.utime(path, (1, 1))
    stray = old(media_root / "stray.png")
    outside = old(tmp_path / "outside.png")
    (media_root / "link.png").symlink_to(outside)
    old(media_root / "mock" / "seed.png")
    # 영상 행이 있는 파일은 남기고, 탈퇴·만료로 행이 사라졌는데 삭제가 실패해 남은 영상은 고아로 찾는다.
    video = old(media_root / "videos" / "growth.mp4")
    left_video = old(media_root / "videos" / "left-after-withdrawal.mp4")
    with seeded_db.begin() as connection:
        connection.execute(text("""INSERT INTO growth_videos(org_id,child_id,requester_id,status,photo_ids,storage_path,size_bytes)
            VALUES (:org,:child,:user,'done',ARRAY[gen_random_uuid(),gen_random_uuid(),gen_random_uuid()],'videos/growth.mp4',1)"""),
            {"org": seed.ORG, "child": seed.CHILD, "user": seed.PARENT})
    (media_root / "fresh.png").write_bytes(b"uploading")
    expected = [f"{seed.demo_id('f05')}.jpg", "stray.png", "videos/left-after-withdrawal.mp4"]   # 지운 글의 사진과 행이 없는 파일

    assert media_sweep.sweep() == expected
    assert stray.exists() and (media_root / expected[0]).exists()
    assert media_sweep.sweep(apply=True) == expected
    assert not stray.exists() and not (media_root / expected[0]).exists() and not left_video.exists()
    remaining = sorted(p.name for p in media_root.iterdir())
    # 프로필·급식 사진(0021)도 하위 폴더(profiles/·meals/)라 고아 점검 대상이 아니에요.
    assert remaining == sorted([f"{seed.demo_id(f'f0{n}')}.jpg" for n in range(1, 5)]
                               + ["fresh.png", "link.png", "meals", "mock", "profiles", "videos"])
    assert video.exists() and outside.exists() and media_sweep.sweep(apply=True) == []


def test_daily_sweep_deletes_only_day_old_files_without_a_row(media_root, seeded_db, monkeypatch, caplog):
    from app import worker
    monkeypatch.setattr(worker, "settings", replace(worker.settings, data_backend="db", run_in="worker"))
    with seeded_db.begin() as connection:
        for name, status in (("[TEST]ready.jpg", "ready"), ("[TEST]removed.jpg", "removed"), ("[TEST]today.jpg", "removed")):
            connection.execute(text("""INSERT INTO class_photos(org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,
                size_bytes,sha256,status) VALUES (:org,:room,:teacher,current_date,:path,'image/jpeg',1,repeat('0',64),:status)"""),
                {"org": seed.ORG, "room": seed.CLASS_STAR, "teacher": seed.TEACHER, "path": name, "status": status})
        live = [seeded for table, column in (("feed_photos", "storage_path"), ("children", "profile_photo_path"), ("meal_photos", "storage_path"))
                for seeded in connection.scalars(text(f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL"))]
    for name in live:
        assert (media_root / name).is_file()
        os.utime(media_root / name, (1, 1))
    recording = old(media_root / "consultations" / "[TEST]recording.webm")
    ready, removed = old(media_root / "[TEST]ready.jpg"), old(media_root / "[TEST]removed.jpg")
    reset = old(media_root / "[TEST]row-gone-after-reset.jpg")
    today = old(media_root / "[TEST]today.jpg")
    os.utime(today, (time.time() - 82800,) * 2)  # 23시간 전

    caplog.set_level(logging.INFO, logger=worker.__name__)
    assert worker.orphan_media() == 2
    assert not removed.exists() and not reset.exists()
    assert ready.exists() and today.exists() and recording.exists()
    assert all((media_root / name).is_file() for name in live)
    assert "count=2" in caplog.text and "[TEST]" not in caplog.text  # 파일 이름은 로그에 남기지 않아요.
    assert worker.orphan_media() == 0 and today.exists()
    os.utime(today, (time.time() - 90000,) * 2)
    assert worker.orphan_media() == 1 and not today.exists()


def test_daily_sweep_stops_when_it_would_delete_more_than_it_keeps(media_root, seeded_db, monkeypatch, caplog):
    from app import worker
    monkeypatch.setattr(worker, "settings", replace(worker.settings, data_backend="db", run_in="worker"))
    with seeded_db.begin() as connection:
        live = media_sweep.live_paths(connection) | media_sweep.live_profiles(connection) | media_sweep.live_videos(connection)
    kept = sum((media_root / name).is_file() for name in live)
    strays = [old(media_root / f"[TEST]{number}.jpg") for number in range(kept + 1)]
    assert kept and media_sweep.sweep() == sorted(path.name for path in strays)

    assert worker.orphan_media() == 0 and all(path.exists() for path in strays)
    assert [record.levelname for record in caplog.records if "정리 멈춤" in record.message] == ["ERROR"]
    assert f"delete={kept + 1} keep={kept}" in caplog.text and "[TEST]" not in caplog.text
    strays.pop().unlink()  # 수가 같으면 지워요.
    assert worker.orphan_media() == kept and not any(path.exists() for path in strays)


@pytest.mark.parametrize("name", ["../outside.png", "/etc/hostname", "mock/../../outside.png", "."])
def test_paths_outside_media_dir_are_refused(media_root, tmp_path, name):
    outside = old(tmp_path / "outside.png")
    with pytest.raises(ValueError):
        media_sweep.safe_path(name)
    withdraw_child.remove_files([name])
    assert outside.exists()


def test_withdraw_dry_run_changes_nothing_then_apply_follows_four_steps(media_root, db_client, seeded_db):
    with seeded_db.begin() as connection:
        card = connection.scalar(text("""
            INSERT INTO cards(org_id,request_id,kind,status) VALUES (:org,:req,'reply_draft','done') RETURNING id
        """), {"org": seed.ORG, "req": seed.REQUEST_COUGH})
        memory = connection.scalar(text("""
            INSERT INTO memories(org_id,owner_id,kind,content,structured,source_card_id)
            VALUES (:org,:owner,'preference','[TEST] 하늘이 하원 메모','{"weekday": 3}',:card) RETURNING id
        """), {"org": seed.ORG, "owner": seed.TEACHER, "card": card})
        other = connection.scalar(text("""
            INSERT INTO memories(org_id,owner_id,kind,content) VALUES (:org,:owner,'tone','[TEST] 남는 기억') RETURNING id
        """), {"org": seed.ORG, "owner": seed.TEACHER})
    parent, class_feed = auth(seed.PARENT), f"{BASE}/classrooms/{seed.CLASS_STAR}/posts"
    solo_file = media.path(f"{SOLO}.jpg")
    before = snapshot(seeded_db)

    todo = withdraw_child.withdraw(seed.CHILD)
    assert (todo["guardian_ids"], todo["memory_ids"]) == ([seed.PARENT], [memory])
    assert ([p["id"] for p in todo["solo_photos"]], todo["shared_photo_ids"]) == ([SOLO], [SHARED])
    assert snapshot(seeded_db) == before and solo_file.exists()
    assert db_client.get(class_feed, headers=parent).status_code == 200

    withdraw_child.withdraw(seed.CHILD, apply=True)
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM child_guardians WHERE child_id=:c"), {"c": seed.CHILD}) == 0
        assert connection.scalar(text("SELECT count(*) FROM feed_photos WHERE id=:p"), {"p": SOLO}) == 0
        assert set(connection.scalars(text("SELECT child_id FROM feed_photo_children WHERE photo_id=:p"),
                                      {"p": SHARED})) == {seed.CHILD, seed.demo_id("503")}
        memories = dict(connection.execute(text("SELECT id,content FROM memories WHERE id IN (:a,:b)"),
                                           {"a": memory, "b": other}).all())
        assert memories == {memory: "", other: "[TEST] 남는 기억"}
        event = connection.execute(text("SELECT actor_type,detail FROM events WHERE action='photo_scope_changed' "
                                        "ORDER BY id DESC LIMIT 1")).one()
    assert event.actor_type == "system" and event.detail["withdrawn"] is True
    assert event.detail["photo_ids"] == [str(SOLO)] and "before" not in event.detail and "after" not in event.detail
    assert not solo_file.exists() and media.path(f"{SHARED}.jpg").exists()
    # 남은 아이가 없는 보호자는 반 칸·원 칸 모두 403이다. 함께 찍힌 사진은 같은 반 노을이 보호자에게 계속 보인다.
    assert db_client.get(class_feed, headers=parent).status_code == 403
    assert db_client.get(f"{BASE}/organizations/{seed.ORG}/posts", headers=parent).status_code == 403
    shared_post = db_client.get(f"{BASE}/posts/{seed.demo_id('e03')}", headers=auth(seed.PARENT_OTHER)).json()["post"]
    assert [p["id"] for p in shared_post["photos"]] == [str(seed.demo_id("f03")), str(SHARED)]

    after = snapshot(seeded_db)
    assert not withdraw_child.pending(withdraw_child.withdraw(seed.CHILD, apply=True))
    assert snapshot(seeded_db) == after


def test_withdraw_without_other_work_records_first_time_and_restores_it(media_root, seeded_db):
    from app.maintenance import after_restore
    with seeded_db.begin() as connection:
        child = connection.scalar(text("""INSERT INTO children(org_id,classroom_id,display_name)
            VALUES (:org,:room,'[TEST] 연결 없음') RETURNING id"""), {"org": seed.ORG, "room": seed.CLASS_STAR})
        since = connection.scalar(text("SELECT now()"))
    assert withdraw_child.pending(withdraw_child.withdraw(child))
    withdraw_child.withdraw(child, apply=True)
    withdraw_child.withdraw(child, apply=True)
    with seeded_db.begin() as connection:
        first = connection.scalar(text("SELECT withdrawn_at FROM children WHERE id=:id"), {"id": child})
        data = after_restore.export(connection, since)
        assert first and len(data["withdrawn_children"]) == 1
        assert data["withdrawn_children"][0]["at"] == first
        connection.execute(text("UPDATE children SET withdrawn_at=NULL WHERE id=:id"), {"id": child})
        assert after_restore.apply(connection, data)["withdrawn_children"] == 1
        assert connection.scalar(text("SELECT withdrawn_at FROM children WHERE id=:id"), {"id": child}) == first


def test_demo_seed_does_not_bring_back_a_withdrawn_child(media_root, seeded_db):
    from db.seeds.demo import seed_demo

    other = next(c for c in seed.CHILDREN if c["id"] == seed.demo_id("503"))
    withdraw_child.withdraw(seed.CHILD, apply=True)
    with seeded_db.begin() as connection:
        connection.execute(text("DELETE FROM child_guardians WHERE child_id=:c"), {"c": other["id"]})
    with seeded_db.begin() as connection:   # SEED_DEMO=true인 API가 다시 뜰 때와 같은 호출
        seed_demo(connection)
    with seeded_db.connect() as connection:
        guardians = connection.execute(text("SELECT child_id,count(*) FROM child_guardians WHERE child_id IN (:a,:b) "
                                            "GROUP BY 1"), {"a": seed.CHILD, "b": other["id"]}).all()
        assert dict(guardians) == {other["id"]: len(other["guardian_ids"])}
        assert connection.scalar(text("SELECT count(*) FROM feed_photos WHERE id=:p"), {"p": SOLO}) == 0
        assert set(connection.scalars(text("SELECT child_id FROM feed_photo_children WHERE photo_id=:p"),
                                      {"p": SHARED})) == {seed.CHILD, other["id"]}
    assert not media.path(f"{SOLO}.jpg").exists() and media.path(f"{SHARED}.jpg").exists()
