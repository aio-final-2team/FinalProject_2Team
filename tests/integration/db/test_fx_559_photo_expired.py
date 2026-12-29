"""[TEST] 하루가 지난 미완료 반 사진은 실패 처리하고 담임에게 알려요."""

from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import text

from app.core import class_photos as rules, media
from app.core.db import transaction
from app.core.errors import ApiError
from app.mock import seed
from app.modules.photos import class_photos, ports, review
from tests.integration.db.test_cards import auth
from tests.integration.db.test_pr2fix_b import design, revoke, teacher as teacher, upload  # noqa: F401

DAY = date(2026, 11, 30)


@pytest.fixture
def expired_photo(teacher, seeded_db, monkeypatch, tmp_path):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(rules, "detect", lambda _: (_ for _ in ()).throw(RuntimeError("detect failed")))
    pid = upload(teacher)
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '25 hours' WHERE id=:id"),
                     dict(id=pid))
    class_photos.run(pid)
    return pid


def photo_status(pid):
    with transaction() as conn:
        return conn.scalar(text("SELECT status FROM class_photos WHERE id=:id"), dict(id=pid))


def notice_rows():
    with transaction() as conn:
        return conn.execute(text("SELECT kind,body,recipient_id FROM notifications WHERE kind='class_photo_failed'"))\
            .mappings().all()


def tried(pid, age):
    """정리를 시도했다가 실패한 기록을 남겨요."""
    with transaction() as conn:
        conn.execute(text("""INSERT INTO events(org_id,actor_type,action,detail,created_at)
            VALUES (:org,'system','tool_failed',jsonb_build_object('tool','photo_analysis','photo_id',CAST(:id AS text)),
                    now()-CAST(:age AS interval))"""), dict(org=seed.ORG, id=str(pid), age=age))


def test_late_consent_photo_is_tried_before_it_expires(teacher, seeded_db, monkeypatch):
    design(monkeypatch, "a")
    pid = upload(teacher)
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '3 days' WHERE id=:id"), dict(id=pid))
    assert class_photos.expire_failed() == []  # 동의가 늦어 아직 한 번도 정리해 보지 않았어요
    assert pid in class_photos.pending()
    tried(pid, "23 hours")
    assert class_photos.expire_failed() == []
    tried(pid, "25 hours")
    assert class_photos.expire_failed() == [pid]
    assert photo_status(pid) == "failed"


def test_expired_photo_is_failed_and_teacher_is_told(expired_photo):
    assert class_photos.expire_failed() == [expired_photo]
    assert photo_status(expired_photo) == "failed"
    with transaction() as conn:
        assert conn.scalar(text("SELECT count(*) FROM events WHERE action='class_photo_failed'")) == 1
    notices = notice_rows()
    assert len(notices) == 1
    assert "다시 올려 주세요" in notices[0]["body"]


def test_notice_carries_the_photo_day_from_its_own_event(db_client, expired_photo):
    """W-8: 알림 글을 바꿔도 활동 날짜는 알림을 만든 이력에서 와요. 이력을 못 찾으면 비워요."""
    class_photos.expire_failed()
    headers = auth(seed.TEACHER)

    def failed():
        items = db_client.get("/api/v1/notifications", headers=headers).json()["items"]
        return next(n for n in items if n["kind"] == "class_photo_failed")

    with transaction() as conn:
        taken_on = conn.scalar(text("SELECT taken_on FROM class_photos WHERE id=:id"), {"id": expired_photo})
        conn.execute(text("""UPDATE notifications SET body='[TEST] 어제 올린 1월 1일 사진',deliver_after=now()
            WHERE kind='class_photo_failed'"""))
    assert failed()["photo_date"] == taken_on.isoformat()
    with transaction() as conn:
        conn.execute(text("UPDATE notifications SET dedupe_key=dedupe_key||'0' WHERE kind='class_photo_failed'"))
    assert "photo_date" not in failed()


def test_photo_before_one_day_stays_in_retry(teacher, seeded_db, monkeypatch):
    pid = upload(teacher)
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '23 hours 59 minutes' WHERE id=:id"),
                     dict(id=pid))
    assert class_photos.expire_failed() == []
    assert pid in class_photos.pending()
    assert not notice_rows()


def test_same_day_photos_share_one_notice(teacher, seeded_db, monkeypatch, tmp_path):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(rules, "detect", lambda _: (_ for _ in ()).throw(RuntimeError()))
    ids = [upload(teacher) for _ in range(3)]
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '25 hours' WHERE id=ANY(:ids)"),
                     dict(ids=ids))
    assert set(class_photos.expire_failed()) == set(ids)
    with transaction() as conn:
        event, = conn.execute(text("SELECT detail FROM events WHERE action='class_photo_failed'" )).scalars().all()
        assert len(event["photo_ids"]) == 3
    assert len(notice_rows()) == 1


def test_second_sweep_does_not_repeat(expired_photo):
    class_photos.expire_failed()
    with transaction() as conn:
        before = (conn.scalar(text("SELECT count(*) FROM events WHERE action='class_photo_failed'")),
                  conn.scalar(text("SELECT count(*) FROM notifications WHERE kind='class_photo_failed'")))
    assert class_photos.expire_failed() == []
    with transaction() as conn:
        after = (conn.scalar(text("SELECT count(*) FROM events WHERE action='class_photo_failed'")),
                 conn.scalar(text("SELECT count(*) FROM notifications WHERE kind='class_photo_failed'")))
    assert after == before


def test_consent_held_photo_is_not_marked_failed(teacher, seeded_db, monkeypatch):
    design(monkeypatch, "a")
    pid = upload(teacher)
    revoke(seed.PARENT, "ai_processing")
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '25 hours' WHERE id=:id"), dict(id=pid))
    assert class_photos.expire_failed() == []
    assert photo_status(pid) == "processing"
    assert not notice_rows()


def test_failed_photo_cannot_be_published(teacher, seeded_db):
    pid = upload(teacher)
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET status='failed' WHERE id=:id"), dict(id=pid))
    with pytest.raises(ApiError) as error:
        class_photos.publish(teacher, seed.CLASS_STAR, DAY, [pid])
    assert error.value.status == 409


def test_batch_review_starts_when_last_photo_expires(teacher, seeded_db, monkeypatch, tmp_path):
    design(monkeypatch, "a")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    data = seed.profile_photo(seed.CHILD).read_bytes()
    batch = [(data, media.inspect(data), None)] * 2
    photos = class_photos.create(teacher, seed.CLASS_STAR, DAY, batch)
    ids = [p["id"] for p in photos]
    monkeypatch.setattr(rules, "detect", lambda _: (200, []))
    class_photos.run(ids[0])
    with transaction() as conn:
        processed = conn.scalar(text("SELECT id FROM class_photos WHERE id=ANY(:ids) AND status<>'processing'"),
                                dict(ids=ids))
        expired = next(pid for pid in ids if pid != processed)
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '25 hours' WHERE id=:id"), dict(id=expired))
        before = conn.scalar(text("""SELECT count(*) FROM agent_reviews r JOIN agent_dispatch d
            ON (d.org_id,d.id)=(r.org_id,r.dispatch_id) WHERE d.source_kind='photo' AND d.source_id=ANY(:ids)"""),
                             dict(ids=[str(i) for i in ids]))
        assert before == 0
    tried(expired, "25 hours")
    assert class_photos.expire_failed() == [expired]
    with transaction() as conn:
        assert conn.scalar(text("""SELECT count(*) FROM agent_reviews r JOIN agent_dispatch d
            ON (d.org_id,d.id)=(r.org_id,r.dispatch_id) WHERE d.source_kind='photo' AND d.source_id=ANY(:ids)"""),
                           dict(ids=[str(i) for i in ids])) == 1


def test_review_error_still_marks_photo_failed(teacher, seeded_db, monkeypatch, tmp_path):
    design(monkeypatch, "a")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    pid = upload(teacher)
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '25 hours' WHERE id=:id"), dict(id=pid))
    tried(pid, "25 hours")
    monkeypatch.setattr(review, "finish", lambda *_: (_ for _ in ()).throw(RuntimeError("review failed")))
    assert class_photos.expire_failed() == [pid]
    assert photo_status(pid) == "failed"
    with transaction() as conn:
        assert conn.scalar(text("SELECT count(*) FROM events WHERE action='class_photo_failed'")) == 1
    assert len(notice_rows()) == 1


def test_failed_cover_photo_only_drops_in_a(teacher, seeded_db):
    pid = upload(teacher)
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET status='failed' WHERE id=:id"), dict(id=pid))
        assert len(ports.cover_photos(conn, seed.ORG, [pid], processing=True)) == 1
        assert len(ports.cover_photos(conn, seed.ORG, [pid], processing=False)) == 0


def test_photo_being_sorted_is_skipped(teacher, seeded_db):
    pid = upload(teacher)
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET created_at=now()-interval '25 hours' WHERE id=:id"), dict(id=pid))
    with transaction() as lock:
        lock.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), dict(key=f"photo:{pid}"))
        assert class_photos.expire_failed() == []
        assert photo_status(pid) == "processing"


def test_legacy_photo_also_expires(expired_photo):
    assert class_photos.expire_failed() == [expired_photo]
    assert photo_status(expired_photo) == "failed"
    assert len(notice_rows()) == 1
