"""[TEST] 지난 2주 가상 자료 시드: 화면이 비지 않게 채우되 오늘 알림장은 남기고, 다시 돌려도 늘지 않아요."""

from dataclasses import replace
from datetime import date, timedelta
from hashlib import sha256

import pytest
from app.core.pii_fields import pii_json
from db.seeds.pii import seed_event_query
from sqlalchemy import text

from app.core import config, media
from app.core.db import transaction
from app.core.schedule import KST
from app.core.users import get_user
from app.mock import seed
from app.modules.daily_notes.notes import pending_medications
from app.modules.feed import feed
from db.seeds import history
from db.seeds.consultations import seed_consultations
from db.seeds.documents import seed_documents

ON = date(2026, 12, 8)  # 화요일. 지난 등원일 열흘은 11/24~12/07이에요.
TABLES = ("daily_note_inputs daily_notes class_photos class_photo_faces feed_posts feed_photos feed_photo_children "
          "feed_comments feed_likes requests request_messages cards approvals consultation_bookings consultation_notes "
          "class_meetups class_meetup_slots class_meetup_rsvps bus_runs bus_run_alerts notifications events").split()
JIA_MEDICATION = seed.demo_id("7202")


@pytest.fixture
def lived(seeded_db, monkeypatch, tmp_path):
    monkeypatch.setattr(media, "settings", replace(config.settings, media_dir=str(tmp_path)))
    with transaction() as connection:
        seed_documents(connection)
        seed_consultations(connection, on=ON)
        history.seed_history(connection, on=ON, relative_requests=True)
    return tmp_path


def rows(sql, *, reads=(), event=False, **values):
    with transaction() as connection:
        return [dict(row) for row in connection.execute(seed_event_query(connection, sql) if event else pii_json(sql, reads=reads), {"org": seed.ORG, **values}).mappings()]


def snapshot():
    with transaction() as connection:
        return {table: sorted(str(sorted(dict(row).items(), key=str)) for row in connection.execute(
            text(f"SELECT * FROM {table} WHERE org_id=:org"), {"org": seed.ORG}).mappings()) for table in TABLES}


def test_rerun_adds_nothing_and_screens_are_filled(lived):
    before = snapshot()
    with transaction() as connection:
        history.seed_history(connection, on=ON, relative_requests=True)
    assert snapshot() == before
    counts = {table: len(found) for table, found in before.items()}
    assert counts["daily_note_inputs"] == 20 and counts["daily_notes"] == 210
    assert counts["feed_posts"] >= 20 and counts["feed_comments"] >= 20 and counts["feed_likes"] >= 60
    assert counts["consultation_notes"] == 3 and counts["class_meetups"] == 3 and counts["bus_runs"] == 10


def test_notes_are_sent_on_past_school_days_and_today_stays_empty(lived):
    notes = rows("""SELECT n.*,i.classroom_id,i.activity_items FROM daily_notes n
        JOIN daily_note_inputs i ON i.id=n.input_id WHERE n.org_id=:org""", reads=('daily_notes.content','daily_notes.ai_original','daily_notes.open_checks','daily_note_inputs.activity_items'))
    days = sorted({note["note_date"] for note in notes})
    assert len(days) == 10 and days[0] == date(2026, 11, 24) and days[-1] == date(2026, 12, 7)
    assert all(day.weekday() < 5 for day in days) and ON not in days
    assert {note["status"] for note in notes} == {"sent"} and not any(note["open_checks"] for note in notes)
    for day in days:
        lines = [next(line["value"] for line in note["content"]["items"] if line["key"] == "child")
                 for note in notes if note["note_date"] == day]
        assert len(lines) == 21 == len(set(lines))  # 아이마다 다른 글
        meal = [line for note in notes if note["note_date"] == day for line in note["content"]["items"]
                if line["key"] == "meal"]
        assert len(meal) == 21 and all("점심" in line["value"] for line in meal)
    # 햇님반도 대표 사진이 붙은 보낸 알림장이 있고, 그 사진은 같은 반·같은 날 사진이에요.
    covered = [note for note in notes if note["classroom_id"] == seed.CLASS_SUN and note["activity_items"]]
    assert covered
    for note in covered:
        photo = rows("SELECT * FROM class_photos WHERE org_id=:org AND id=:id",
                     id=note["activity_items"][0]["cover_photo_id"])[0]
        assert (photo["classroom_id"], photo["taken_on"], photo["status"]) == (
            seed.CLASS_SUN, note["note_date"], "published")
    notices = rows("SELECT read_at FROM notifications WHERE org_id=:org AND kind='note_sent'")
    assert any(row["read_at"] for row in notices) and any(row["read_at"] is None for row in notices)


def test_every_child_has_three_feed_photos_so_growth_video_can_start(lived):
    tagged = {row["child_id"]: row["count"] for row in rows(
        "SELECT child_id,count(*) FROM feed_photo_children WHERE org_id=:org GROUP BY 1")}
    assert all(tagged.get(child["id"], 0) >= 3 for child in seed.CHILDREN)
    # 성장 영상은 보호자가 앨범에서 볼 수 있는 아이 사진을 세요(core/growth_videos.py).
    for parent, child, classroom in ((seed.PARENT, seed.CHILD, seed.CLASS_STAR),
                                     (seed.PARENT_OTHER, seed.demo_id("503"), seed.CLASS_STAR),
                                     (seed.PARENT_OTHER, seed.CHILD_OTHER, seed.CLASS_SUN)):
        user = get_user(parent)
        seen = {photo["id"] for lane, target in (("org", seed.ORG), ("class", classroom))
                for photo in feed.album(user, lane, target, child, 1, 12, "-created_at")["items"]}
        assert len(seen) >= 3
    sun_posts = rows("SELECT * FROM feed_posts WHERE org_id=:org AND lane='class' AND classroom_id=:class",
                     **{"class": seed.CLASS_SUN}, reads=('feed_posts.body',))
    assert len(sun_posts) >= 2  # 다른 반 글이 섞이는지 볼 햇님반 글


def test_class_photos_have_real_files_faces_and_mixed_states(lived):
    photos = rows("SELECT * FROM class_photos WHERE org_id=:org")
    for classroom in (seed.CLASS_STAR, seed.CLASS_SUN):
        own = [photo for photo in photos if photo["classroom_id"] == classroom]
        assert len(own) >= 12 and {"ready", "published", "blurry"} <= {photo["status"] for photo in own}
    for photo in photos:
        data = media.read(photo["storage_path"], field="media.class_photo")
        assert sha256(data).hexdigest() == photo["sha256"] and history.photo_bytes(photo["id"]) == data
    faces = rows("""SELECT f.decision,f.child_id,p.classroom_id,c.classroom_id AS child_class
        FROM class_photo_faces f JOIN class_photos p ON p.id=f.photo_id
        LEFT JOIN children c ON c.id=f.child_id WHERE f.org_id=:org""")
    assert {"auto", "ambiguous", "unknown"} == {face["decision"] for face in faces}
    assert not rows("SELECT id FROM class_photo_faces WHERE org_id=:org AND child_id IS NULL AND embedding IS NOT NULL")
    assert all(face["child_class"] == face["classroom_id"] for face in faces if face["child_id"])
    assert all((face["child_id"] is not None) == (face["decision"] == "auto") for face in faces)


def test_relative_requests_keep_todays_medication_open_and_finish_past_care(lived):
    jia = rows("SELECT * FROM requests WHERE org_id=:org AND id=:id", id=JIA_MEDICATION, reads=('requests.title', 'requests.body', 'requests.care_detail'))[0]
    assert jia["created_at"].astimezone(KST).date() == ON and jia["status"] == "received"
    with transaction() as connection:
        assert pending_medications(connection, seed.ORG, ON, seed.CLASS_STAR) >= 2
    # 날짜 없는 예시 요청(노을 귀가)은 시드를 실제로 돌린 시각에 생겨서 여기서는 빼요.
    care = rows("SELECT * FROM requests WHERE org_id=:org AND type IN ('medication','pickup') AND id<>:skip",
                skip=seed.REQUEST_PICKUP, reads=('requests.title', 'requests.body', 'requests.care_detail'))
    past = [req for req in care if req["created_at"].astimezone(KST).date() < ON]
    assert len(past) >= 12 and {req["status"] for req in past} == {"completed"}
    assert all(req["created_at"].astimezone(KST).weekday() < 5 for req in care)
    assert max(req["created_at"] for req in care) - min(req["created_at"] for req in care) > timedelta(days=9)
    done = [row for row in rows("""SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail
        FROM events WHERE org_id=:org AND request_id=ANY(:ids)""", event=True, ids=[req["id"] for req in past])
        if row['detail'].get('care_decision') == 'complete']
    assert len(done) == len(past) and all(row["detail"]["result_line"] for row in done)
    inbox = {(row["type"], row["status"], row["risk_level"]) for row in rows(
        "SELECT type,status,risk_level FROM requests WHERE org_id=:org AND client_request_id LIKE 'history:%'")}
    assert {("complaint", "escalated", "urgent"), ("complaint", "escalated", "uncertain"),
            ("complaint", "awaiting_review", "normal"), ("complaint", "on_hold", "normal"),
            ("complaint", "completed", "normal"), ("inquiry", "awaiting_review", "normal")} <= inbox
    reports = rows("""SELECT c.assignee_id FROM cards c JOIN requests r ON r.id=c.request_id
        WHERE c.org_id=:org AND c.kind='director_report' AND c.status='pending' AND r.risk_level='urgent'""")
    assert [row["assignee_id"] for row in reports] == [seed.DIRECTOR]
    assert not rows("SELECT 1 FROM notifications WHERE org_id=:org AND status='pending'")


def test_demo_org_keeps_fixture_request_dates_and_weekend_run_works(seeded_db, monkeypatch, tmp_path):
    monkeypatch.setattr(media, "settings", replace(config.settings, media_dir=str(tmp_path)))
    saturday = date(2026, 12, 5)
    with transaction() as connection:
        history.seed_history(connection, on=saturday)
    jia = rows("SELECT * FROM requests WHERE org_id=:org AND id=:id", id=JIA_MEDICATION, reads=('requests.title', 'requests.body', 'requests.care_detail'))[0]
    assert jia["created_at"].astimezone(KST).date() == date(2026, 11, 20) and jia["status"] == "received"
    days = {row["note_date"] for row in rows("SELECT note_date FROM daily_note_inputs WHERE org_id=:org")}
    assert max(days) == date(2026, 12, 4) and all(day.weekday() < 5 for day in days)
    # 식단 자료가 없는 DB에서도 알림장은 만들어지고 식사 줄만 빠져요.
    assert not [row for row in rows("SELECT content FROM daily_notes WHERE org_id=:org", reads=('daily_notes.content',))
                if any(item.get("key") == "meal" for item in row["content"].get("items", []))]


def test_consultations_meetups_and_bus_runs(lived):
    bookings = rows("""SELECT b.*,lower(b.period) AS start,n.status AS note_status,n.audio_path
        FROM consultation_bookings b LEFT JOIN consultation_notes n ON n.booking_id=b.id WHERE b.org_id=:org""", reads=('consultation_bookings.video_room',))
    past = [b for b in bookings if b["start"].astimezone(KST).date() < ON]
    ahead = [b for b in bookings if b["start"].astimezone(KST).date() >= ON]
    assert len(past) == 6 and {b["status"] for b in past} == {"done"}
    assert [b["note_status"] for b in past].count("confirmed") == 3 and not any(b["audio_path"] for b in past)
    assert len(ahead) == 4 and [b["mode"] for b in ahead].count("video") == 1
    meetups = rows("""SELECT m.*,ARRAY(SELECT start_at FROM class_meetup_slots s WHERE s.meetup_id=m.id) AS starts,
        (SELECT count(*) FROM class_meetup_rsvps r WHERE r.meetup_id=m.id AND r.attendance='yes') AS yes
        FROM class_meetups m WHERE m.org_id=:org""", reads=('class_meetups.title', 'class_meetups.place'))
    assert sorted(m["status"] for m in meetups) == ["fixed", "open", "open"] and all(m["yes"] for m in meetups)
    event = history.event_day(ON)
    assert event == date(2026, 12, 11)  # 원 일정표의 재롱잔치 총연습
    assert any(m["status"] == "open" and [s.astimezone(KST).date() for s in m["starts"]] == [event] for m in meetups)
    runs = rows("SELECT * FROM bus_runs WHERE org_id=:org")
    assert len(runs) == 10 and {run["status"] for run in runs} == {"ended"}
    assert all(set(run["stop_arrivals"]) == {str(stop["id"]) for stop in seed.BUS_STOPS} for run in runs)
    assert len(rows("SELECT 1 FROM bus_run_alerts WHERE org_id=:org")) == 20
