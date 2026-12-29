"""[TEST] 사진 처리·표지·마감은 각 사건을 시작한 경로의 규칙을 따른다."""

from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import text

from agents.photos.faces import Face
from app.api.schemas.actions import NoteDraftIn
from app.core import class_photos as rules, config, media, users
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.errors import ApiError
from app.mock import seed
from app.modules.daily_notes import day_close_tools, notes
from app.modules.orchestration.interfaces import Incident, WorkItem
from app.modules.orchestration.scope import build_scope
from app.modules.photos import class_photos, ports
from tests.integration.db.test_class_photos import complete_photo_roster

DAY = date(2026, 11, 30)
OTHER = seed.demo_id("503")


def design(monkeypatch, name):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=name))


@pytest.fixture
def teacher(seeded_db, monkeypatch, tmp_path):
    design(monkeypatch, "legacy")
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    return users.get_user(seed.TEACHER)


def upload(teacher):
    data = seed.profile_photo(seed.CHILD).read_bytes()
    photo, = class_photos.create(teacher, seed.CLASS_STAR, DAY, [(data, media.inspect(data), None)])
    return photo["id"]


def analyze(monkeypatch, teacher, pid, *children):
    faces = [Face([i, 0, i + 1, 1], .99, [1.0] * 512) for i in range(len(children))]
    monkeypatch.setattr(rules, "detect", lambda _: (200, faces))
    monkeypatch.setattr(rules, "decide", lambda found, *_: [
        dict(face=f, decision="auto", child_id=c, candidates=[]) for f, c in zip(found, children)])
    # 처리 순서(반마다 한 장씩)는 test_class_photos.py가 봐요. 여기선 고른 사진 한 장만 정리해요.
    class_photos._run(pid, transaction)
    photo = next(p for p in class_photos.day(teacher, seed.CLASS_STAR, DAY)["items"] if p["id"] == pid)
    assert photo["status"] == "ready"
    return photo["faces"]


def revoke(user, item):
    with transaction() as conn:
        assert conn.execute(text("""
            DELETE FROM user_consents WHERE user_id=:user AND item=:item AND terms_version=:v
        """), dict(user=user, item=item, v=CONSENT_VERSION)).rowcount == 1


@pytest.mark.parametrize("before_detection", [True, False])
def test_legacy_unrelated_missing_ai_consent(teacher, monkeypatch, before_detection):
    pid = upload(teacher)
    if before_detection:
        revoke(seed.PARENT_OTHER, "ai_processing")
    face, = analyze(monkeypatch, teacher, pid, seed.CHILD)
    if not before_detection:
        revoke(seed.PARENT_OTHER, "ai_processing")
    design(monkeypatch, "a")
    assert class_photos.assign(teacher, pid, face["id"], seed.CHILD)["child_id"] == seed.CHILD


def draft_cover(teacher, monkeypatch, pid):
    monkeypatch.setattr(notes, "dispatch", lambda *_: None)
    body = NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=DAY, supplies="", activity_items=[
        dict(title="[TEST] 산책", text="[TEST] 산책했어요.", confirmed=True, sources=["teacher"], cover_photo_id=pid)])
    result, created = notes.draft(teacher, body, None)
    assert created
    return result["input_id"], body


def test_legacy_processing_cover_requires_sent_note_for_this_family(teacher, monkeypatch):
    pid = upload(teacher)
    key, _ = draft_cover(teacher, monkeypatch, pid)
    parent = users.get_user(seed.PARENT)
    with pytest.raises(ApiError, match="NOT_FOUND"):
        class_photos.file(parent, pid)
    with transaction() as conn:
        conn.execute(text("""
            INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,confirmed_by,confirmed_at,sent_at)
            VALUES (:org,:key,:child,:day,'sent',:teacher,now(),now())
        """), dict(org=seed.ORG, key=key, child=seed.CHILD, day=DAY, teacher=teacher.id))
    assert class_photos.file(parent, pid)["id"] == pid
    with pytest.raises(ApiError, match="NOT_FOUND"):
        class_photos.file(users.get_user(seed.PARENT_OTHER), pid)


@pytest.mark.parametrize("retry", [False, True])
def test_legacy_cover_survives_switch_to_a(teacher, monkeypatch, retry):
    pid = upload(teacher)
    key, body = draft_cover(teacher, monkeypatch, pid)
    design(monkeypatch, "a")
    if retry:
        result, created = notes.draft(teacher, body, None)
        assert not created and result["input_id"] == key
    else:
        with transaction() as conn:
            cover, = notes.photos_by_note(conn, seed.ORG, [dict(id=key, input_id=key, child_id=seed.CHILD)])[key]
            assert cover["photo_id"] == pid


def test_a_cover_still_excludes_processing_after_switch_to_legacy(teacher, monkeypatch):
    design(monkeypatch, "a")
    pid = upload(teacher)
    analyze(monkeypatch, teacher, pid, seed.CHILD)
    key, body = draft_cover(teacher, monkeypatch, pid)
    design(monkeypatch, "legacy")
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET status='processing' WHERE id=:pid"), dict(pid=pid))
        assert notes.photos_by_note(conn, seed.ORG, [dict(id=key, input_id=key, child_id=seed.CHILD)])[key] == []
    with pytest.raises(ApiError, match="VALIDATION_FAILED"):
        notes.draft(teacher, body, None)


@pytest.mark.parametrize("path", ["legacy", "a"])
def test_group_photo_after_class_transfer(teacher, monkeypatch, path):
    design(monkeypatch, path)
    pid = upload(teacher)
    analyze(monkeypatch, teacher, pid, seed.CHILD, OTHER)
    complete_photo_roster(("db", None))
    class_photos.publish(teacher, seed.CLASS_STAR, DAY, [pid])
    parent = users.get_user(seed.PARENT)
    with transaction() as conn:
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                     dict(room=seed.CLASS_SUN, child=OTHER))
    design(monkeypatch, "a" if path == "legacy" else "legacy")
    # 같이 찍힌 아이가 반을 옮겨도 우리 집 앨범은 그대로예요. 옮긴 아이의 집은 사진을 시작한 경로의 규칙을 따라요.
    for reader, shown in ((parent, True), (users.get_user(seed.PARENT_OTHER), path == "legacy")):
        assert [p["id"] for p in class_photos.parent_list(reader)["items"]] == ([pid] if shown else [])
        if shown:
            assert class_photos.file(reader, pid)["id"] == pid
        else:
            with pytest.raises(ApiError, match="NOT_FOUND"):
                class_photos.file(reader, pid)


@pytest.mark.parametrize(("path", "count"), [("legacy", 0), ("a", 1)])
def test_published_blur_in_day_close(teacher, monkeypatch, path, count):
    design(monkeypatch, path)
    pid = upload(teacher)
    with transaction() as conn:
        conn.execute(text("UPDATE class_photos SET status='blurry',blur_score=1 WHERE id=:pid"), dict(pid=pid))
    toolbox = day_close_tools.DayCloseToolbox(teacher, seed.CLASS_STAR, DAY, None)
    assert toolbox.snapshot()["blurry_count"] == 1
    class_photos.publish(teacher, seed.CLASS_STAR, DAY, [pid])
    assert toolbox.snapshot()["blurry_count"] == count


def test_split_guardian_consents_do_not_combine(teacher, monkeypatch):
    design(monkeypatch, "a")
    pid = upload(teacher)
    analyze(monkeypatch, teacher, pid, seed.CHILD)
    with transaction() as conn:
        conn.execute(text("""
            INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:parent,'other')
        """), dict(org=seed.ORG, child=seed.CHILD, parent=seed.PARENT_OTHER))
        target = build_scope(conn, seed.ORG, teacher, classroom_id=seed.CLASS_STAR)
    revoke(seed.PARENT, "child_face")
    with transaction() as conn:
        row, = ports.photo_results(conn, seed.ORG, target, (pid,))
        assert row["ai_allowed"] and not row["consent_missing"]
    revoke(seed.PARENT_OTHER, "ai_processing")
    with transaction() as conn:
        row, = ports.photo_results(conn, seed.ORG, target, (pid,))
        assert (row["ai_allowed"], row["consent_missing"]) == (False, True)
    with pytest.raises(ApiError, match="INVALID_TRANSITION"):
        class_photos.publish(teacher, seed.CLASS_STAR, DAY, [pid])


def test_photo_reads_recheck_current_assignment(teacher, monkeypatch):
    design(monkeypatch, "a")
    pid = upload(teacher)
    analyze(monkeypatch, teacher, pid, seed.CHILD)
    with transaction() as conn:
        target = build_scope(conn, seed.ORG, teacher, classroom_id=seed.CLASS_STAR, child_id=seed.CHILD)
        tools = ports.PhotoTools()
        assert tools.photo_results(conn, seed.ORG, target, (pid,))
        conn.execute(text("""
            UPDATE classroom_staff SET valid_to=CAST(:today AS date)-1 WHERE user_id=:user AND classroom_id=:room
        """), dict(today=target.today, user=teacher.id, room=target.classroom_id))
        for read, arg in [(ports.photo_results, (pid,)), (ports.child_photos, DAY), (ports.day_status, DAY)]:
            with pytest.raises(ApiError, match="NOT_FOUND"):
                read(conn, seed.ORG, target, arg)
        event = Incident(seed.ORG, pid, "photo", pid, 1, None, target, "[TEST]")
        with pytest.raises(ApiError, match="NOT_FOUND"):
            tools.review_photos(conn, seed.ORG, event, WorkItem(1, "photo"))


def test_repeated_face_confirmation_keeps_one_review_and_gallery_row(teacher, monkeypatch):
    design(monkeypatch, "a")
    pid = upload(teacher)
    face, = analyze(monkeypatch, teacher, pid, seed.CHILD)

    def saved():
        with transaction() as conn:
            versions = conn.scalars(text("""
                SELECT r.input_version FROM agent_reviews r JOIN agent_dispatch d ON r.dispatch_id=d.id
                WHERE d.source_kind='photo' AND d.source_id=:pid ORDER BY r.input_version
            """), dict(pid=str(pid))).all()
            events = conn.scalars(text("""
                SELECT id FROM events WHERE action='class_photo_face_decided' AND detail->>'face_id'=:face
            """), dict(face=str(face["id"]))).all()
            gallery = conn.scalars(text("""
                SELECT id FROM face_gallery WHERE source_face_id=:face AND source='confirmed'
            """), dict(face=face["id"])).all()
            return versions, events, gallery

    first = class_photos.assign(teacher, pid, face["id"], seed.CHILD)
    before = saved()
    assert [len(rows) for rows in before] == [2, 1, 1]
    design(monkeypatch, "legacy")
    assert class_photos.assign(teacher, pid, face["id"], seed.CHILD) == first
    assert saved() == before
    class_photos.assign(teacher, pid, face["id"], OTHER)
    assert [len(rows) for rows in saved()] == [3, 2, 1]


def test_corrected_note_drops_cover_when_original_activity_is_removed(teacher, monkeypatch):
    pid = upload(teacher)
    analyze(monkeypatch, teacher, pid, seed.CHILD)
    key, _ = draft_cover(teacher, monkeypatch, pid)
    note = dict(id=key, input_id=key, child_id=seed.CHILD, corrected_at=None,
                content={"items": [{"key": "day", "value": "[TEST] 산책했어요."}]})
    with transaction() as conn:
        assert [p["photo_id"] for p in notes.photos_by_note(conn, seed.ORG, [note])[key]] == [pid]
        note["corrected_at"] = "2026-12-28T12:00:00+09:00"
        assert [p["photo_id"] for p in notes.photos_by_note(conn, seed.ORG, [note])[key]] == [pid]
        note["content"]["items"][0]["value"] = "[TEST] 산책 했어요!\n[TEST] 간식도 먹었어요."  # 띄어쓰기만 고치고 한 줄 더했어요
        assert [p["photo_id"] for p in notes.photos_by_note(conn, seed.ORG, [note])[key]] == [pid]
        note["content"]["items"][0]["value"] = "[TEST] 오늘은 실내에서 놀았어요."
        assert notes.photos_by_note(conn, seed.ORG, [note])[key] == []
