"""[TEST] 사진 처리 단계와 교사의 최초 자동 태그 검토를 잇는다."""

from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import text

from app.core import config, media, note_activities, users
from app.mock import seed
from app.modules.daily_notes import notes
from app.modules.photos import class_photos
from tests.integration.db.test_pr2fix_b import DAY, analyze, upload

PRIVATE = "[TEST] 원문 사진 제목"


@pytest.fixture(params=["legacy", "a"])
def teacher(request, seeded_db, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=request.param))
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    return users.get_user(seed.TEACHER)


def test_upload_wait_and_auto_tag_review(teacher, seeded_db, monkeypatch, caplog):
    caplog.set_level("INFO", logger="app")
    data = seed.profile_photo(seed.CHILD).read_bytes()
    photos = class_photos.create(teacher, seed.CLASS_STAR, DAY, [(data, media.inspect(data), None)] * 2)
    pid = photos[0]["id"]
    analyze(monkeypatch, teacher, photos[1]["id"], seed.CHILD)
    face, = analyze(monkeypatch, teacher, pid, seed.CHILD)
    class_photos.assign(teacher, pid, face["id"], None)
    with seeded_db.connect() as conn:
        detail = conn.scalar(text("SELECT detail FROM events WHERE action='class_photo_face_decided'"))
        assert PRIVATE not in str(detail) and "embedding" not in str(detail) and "box" not in str(detail)
        assert detail["training_band"] and detail["reviewed"] and detail["corrected"]
        batch = conn.scalar(text("SELECT id FROM events WHERE action='class_photo_uploaded' ORDER BY id DESC LIMIT 1"))
    wait = [m for m in caplog.messages if f"batch_id={batch} " in m and "last_wait_ms=" in m]
    assert len(wait) == 1 and f"classroom_id={seed.CLASS_STAR}" in wait[0] and "first_wait_ms=" in wait[0]
    assert any("first_pass=True" in m and "rechecked=False" in m for m in caplog.messages)
    assert PRIVATE not in caplog.text


def test_photo_activity_transfer_observes_existing_decision(teacher, monkeypatch, caplog):
    caplog.set_level("INFO", logger="app")
    pid = upload(teacher)
    analyze(monkeypatch, teacher, pid)
    body = note_activities.ActivitySuggestIn(note_date=date.fromisoformat(str(DAY)), photo_ids=[pid], teacher_text=PRIVATE)
    monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    monkeypatch.setattr(note_activities, "bounded_openai", lambda payload, photos: note_activities.mock_suggest(payload))
    # 교사가 아이 없음을 확인하기 전에는 보내지 않은 사진으로, 확인한 뒤에는 보낸 사진으로 남아요.
    assert notes.suggest_activities(teacher, seed.CLASS_STAR, body).skipped_photo_count == 1
    sent = [m for m in caplog.messages if "consent_state=" in m]
    assert len(sent) == 1 and "detection_state=undetected" in sent[0] and "allowed=False blocked=True" in sent[0]
    class_photos.confirm_no_children(teacher, pid, True)
    assert notes.suggest_activities(teacher, seed.CLASS_STAR, body).activities
    sent = [m for m in caplog.messages if "consent_state=" in m]
    assert len(sent) == 2 and "allowed=True blocked=False" in sent[1]
    assert PRIVATE not in caplog.text


def test_only_explicit_group_decisions_count(seeded_db):
    from app.modules.photos import audit

    teacher = users.get_user(seed.TEACHER)
    with seeded_db.begin() as conn:
        post_id = conn.scalar(text("SELECT id FROM feed_posts WHERE org_id=:org LIMIT 1"), {"org": seed.ORG})
        audit.record_group_review(conn, teacher, post_id, [])
        with pytest.raises(ValueError):
            audit.record_group_review(conn, teacher, post_id, [(PRIVATE, True)])
        audit.record_group_review(conn, teacher, post_id, [(1, True), (1, False), (6, False)])
        rows = conn.scalars(text("SELECT detail FROM events WHERE detail->>'tool'='photo_group_review' ORDER BY id")).all()
        assert PRIVATE not in str(rows)
        assert [(r["distance_band"], r["reviewed_pairs"], r["split_pairs"]) for r in rows] == [
            ("1", 2, 1), ("6", 1, 0)]
