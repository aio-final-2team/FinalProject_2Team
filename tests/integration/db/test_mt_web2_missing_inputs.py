"""[TEST] 교사 마감에서만 보이는 빈 칸. 발송·보류와 비공개 준비 메모 경계를 검사한다."""

from datetime import datetime, timedelta
from uuid import uuid4

from fastapi import BackgroundTasks
from sqlalchemy import text
from app.core.pii_fields import pii_text

from app.api.schemas.actions import NoteDraftIn
from app.core import media, users
from app.core.auth import issue_token
from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import notes, runner
from tests.integration.db import test_pr2fix_b as photos
from tests.integration.db.test_a_schedule import booked as booked, run
from tests.integration.db.test_daily_notes_runner import BASE, batch, design_a as design_a, draft, teacher as teacher

ROOM = seed.CLASS_STAR
FIRST, SECOND = seed.CHILD, seed.demo_id("503")
TODAY = datetime.now(KST).date()
MEMO = "[TEST] 종이비행기를 접었어요"
CARE = "[TEST] 하원 시간 확인 부탁해요"
ACTIVITY = "[TEST] 비행기 놀이"
REVIEWS = BASE + "/staff/reviews"


def auth(key):
    return {"Authorization": "Bearer " + issue_token(users.get_user(key))}


def listing(client, actor, day=TODAY):
    return client.get(BASE + "/daily-notes", headers=actor, params={"date": str(day), "classroom_id": str(ROOM)})


def observe(conn, child):
    return conn.scalar(pii_text('\n        INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)\n        VALUES (:org,:room,:child,:day,:memo,:teacher) RETURNING id\n    ', writes={"memo": "daily_records.body"}), dict(org=seed.ORG, room=ROOM, child=child, day=TODAY, memo=MEMO, teacher=seed.TEACHER))


def assert_no_body(engine, fields):
    with engine.connect() as conn:
        records = list(conn.scalars(text("SELECT detail FROM events")))
        records += list(conn.scalars(text("SELECT payload FROM agent_reviews")))
    for body in (ACTIVITY, CARE, MEMO):
        assert body not in str(fields) and body not in str(records)


def test_only_child_without_own_photo_and_no_send_effect(db_client, seeded_db, teacher, monkeypatch, tmp_path):
    from dataclasses import replace

    with seeded_db.begin() as conn:
        conn.execute(text("""
            UPDATE children SET classroom_id=:other WHERE classroom_id=:room AND id NOT IN (:first,:second)
        """), dict(room=ROOM, other=seed.CLASS_SUN, first=FIRST, second=SECOND))
        observation = observe(conn, SECOND)
    for parent, child in ((seed.PARENT, FIRST), (seed.PARENT_OTHER, SECOND)):
        created = db_client.post(BASE + "/requests", headers=auth(parent), json={
            "client_request_id": str(uuid4()), "child_id": str(child), "type": "pickup",
            "body": CARE, "pickup_time": "16:30"})
        assert created.status_code == 202, created.text
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(photos, "DAY", TODAY)
    actor = users.get_user(seed.TEACHER)
    pid = photos.upload(actor)
    photos.analyze(monkeypatch, actor, pid, FIRST)
    photos.design(monkeypatch, "a")
    created = draft(db_client, teacher, supplies="", child_memos=[dict(child_id=str(FIRST), memo=MEMO)],
                    activity_items=[dict(title="[TEST] 비행기", text=ACTIVITY, confirmed=True,
                                         sources=["teacher"], cover_photo_id=str(pid))])
    assert created.status_code == 202, created.text
    data = listing(db_client, teacher).json()
    assert data["total"] == 2 and all(n["photos"] for n in data["items"])
    assert data["missing_fields"] == {str(SECOND): ["photo"]}
    next_page = db_client.get(BASE + "/daily-notes", headers=teacher, params={
        "date": str(TODAY), "classroom_id": str(ROOM), "page": 3, "size": 1}).json()
    assert next_page["items"] == [] and next_page["missing_fields"] == data["missing_fields"]
    assert_no_body(seeded_db, data["missing_fields"])
    assert listing(db_client, auth(seed.TEACHER_OTHER)).status_code in (403, 404)
    assert "missing_fields" not in listing(db_client, auth(seed.DIRECTOR)).json()
    assert "missing_fields" not in listing(db_client, auth(seed.PARENT)).json()

    # 현재 관찰 및 사진 동의로 다시 계산한다. 설정을 끈 뒤에도 이 마감은 A에 속한다.
    photos.design(monkeypatch, "legacy")
    with seeded_db.begin() as conn:
        conn.execute(pii_text('UPDATE daily_records SET deleted_at=now(),body=:empty WHERE id=:id', writes={"empty": "daily_records.body"}, defaults={"empty": ""}), dict(id=observation))
    photos.revoke(seed.PARENT, "child_face")
    fields = listing(db_client, teacher).json()["missing_fields"]
    assert fields == {str(FIRST): ["photo"], str(SECOND): ["observation", "photo"]}
    for item in data["items"]:
        assert "missing_fields" not in str(item)
        confirmed = db_client.patch(f"{BASE}/daily-notes/{item['id']}", headers=teacher,
                                    json={"confirm": True, "resolved_checks": [c["id"] for c in item["open_checks"]]})
        assert confirmed.status_code == 200, confirmed.text
    sent = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert sent.json()["sent_count"] == 2
    family = listing(db_client, auth(seed.PARENT))
    assert family.json()["total"] == 1 and "missing_fields" not in family.text
    assert "missing_fields" not in listing(db_client, teacher).json()
    assert_no_body(seeded_db, fields)


def test_h5_no_drafts_still_shows_roster(db_client, seeded_db, teacher, design_a):
    day = TODAY - timedelta(days=365)
    body = NoteDraftIn(classroom_id=ROOM, note_date=day, activities=ACTIVITY, supplies="")
    job, _ = notes.draft(users.get_user(seed.TEACHER), body, BackgroundTasks())
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE daily_note_inputs SET activities=NULL WHERE id=:id"), dict(id=job["input_id"]))
    runner.run_daily_note_drafts(job["input_id"])
    data = listing(db_client, teacher, day).json()
    assert data["items"] == []
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT code FROM agent_holds")) == "H5"
        children = conn.scalars(text("SELECT id FROM children WHERE classroom_id=:room"), dict(room=ROOM))
        assert data["missing_fields"] == {str(c): ["activity", "observation", "care", "photo"] for c in children}
    assert_no_body(seeded_db, data["missing_fields"])


def test_legacy_batch_never_adds_fields(db_client, seeded_db, teacher, monkeypatch):
    photos.design(monkeypatch, "legacy")
    assert draft(db_client, teacher, supplies="", activities=ACTIVITY).status_code == 202
    photos.design(monkeypatch, "a")
    data = listing(db_client, teacher).json()
    assert data["items"] and "missing_fields" not in str(data)
    assert_no_body(seeded_db, {})


def test_preparation_gaps_only_for_current_booking_teacher(db_client, seeded_db, teacher, booked):
    bid, _ = booked
    review = run(seeded_db, "consult_prep", bid)
    assert set(review["payload"]) == {"summary"} and MEMO not in str(review["payload"])

    def read():
        item, = db_client.get(REVIEWS, headers=teacher).json()["items"]
        # 목록은 조회한 담임에게만 준비 근거를 보여 주고(공용 검토표에는 저장하지 않아요), 저장된 검토에는 남기지 않아요.
        assert item["id"] == str(review["id"])
        return item["missing_fields"]

    assert read() == ["previous_record", "observation"]
    with seeded_db.begin() as conn:
        observe(conn, FIRST)
    assert read() == ["previous_record"]
    for key in (seed.TEACHER_OTHER, seed.DIRECTOR):
        assert db_client.get(REVIEWS, headers=auth(key)).json()["items"] == []
    assert db_client.get(REVIEWS, headers=auth(seed.PARENT)).status_code == 403
    assert_no_body(seeded_db, read())
