"""[TEST] 활동이 비거나 이미 발송한 날의 마감 신호와 교사 검토."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text
from app.core.pii_fields import event_write
from app.core.pii_fields import pii_json


from app.api.schemas.actions import NoteBatchIn, NoteCorrectIn, NoteDraftIn
from app.api.schemas.agent_reviews import ReviewDecision
from app.core import users
from app.core.errors import ApiError
from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import notes, review, runner
from app.modules.orchestration import review_actions
from db.seeds.history import hid, seed_notes
from tests.integration.db.test_daily_notes_runner import draft, teacher as teacher
from tests.integration.db.test_pr2fix_b import design
from tests.integration.db.test_r2fix_e import reviews_for

DAY = datetime.now(KST).date() - timedelta(days=7)
ROOM = seed.CLASS_STAR


def signal(user, activities=None, child=seed.CHILD, day=DAY, items=()):
    fields = dict(classroom_id=ROOM, note_date=day)
    body = (NoteDraftIn(**fields, activities=activities, activity_items=items, supplies="")
            if activities or items else NoteBatchIn(**fields))
    tasks = BackgroundTasks()
    result, created = notes.draft(user, body, tasks, closing=True, child_id=child)
    if created and result["draft_status"] == "queued":
        runner.run_daily_note_drafts(result["input_id"])
    return result["input_id"]


def record(conn, memo, child=seed.CHILD, *, day=DAY, deleted=False):
    conn.execute(pii_json("""
        INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id,deleted_at)
        VALUES (:org,:room,:child,:day,:memo,:teacher,:removed)
    """, writes={'memo': 'daily_records.body'}), dict(org=seed.ORG, room=ROOM, child=child, day=day, memo=memo, teacher=seed.TEACHER,
               removed=datetime.now(KST) if deleted else None))


def test_missing_activity_then_teacher_input(db_client, teacher, seeded_db, monkeypatch):
    design(monkeypatch, "a")
    user = users.get_user(seed.TEACHER)
    # N04·N05. 같은 반 다른 아이, 전날, 지운 메모는 오늘 이 아이의 근거가 아니다.
    with seeded_db.begin() as conn:
        record(conn, "왕관", deleted=True)
        record(conn, "털실", day=DAY - timedelta(days=1))
        record(conn, "다른 아이", seed.demo_id("503"))
    assert draft(db_client, teacher, note_date=str(DAY), activities=" ").status_code == 422
    key = signal(user)
    assert signal(user) == key
    with seeded_db.connect() as conn:
        row = conn.execute(pii_json("""
            SELECT r.kind,r.child_id,r.payload,d.status,h.code FROM agent_reviews r
            JOIN agent_dispatch d ON r.dispatch_id=d.id JOIN agent_holds h ON h.dispatch_id=d.id
            WHERE r.incident_id=:id
        """, reads=('agent_reviews.payload',)), dict(id=key)).one()
        assert (row.kind, row.child_id, row.status, row.code) == ("needs_info", seed.CHILD, "held", "H5")
        assert "활동" in row.payload["text"] and "확인" in row.payload["text"]
        assert not conn.scalar(text("SELECT count(*) FROM daily_notes WHERE input_id=:id"), dict(id=key))
    response = draft(db_client, teacher, note_date=str(DAY), activities="큰 천으로 파도를 만들었어요.", supplies="")
    assert response.status_code == 202 and response.json()["input_id"] == str(key)
    assert signal(user, "다른 활동") == key
    assert not reviews_for(user, key)
    with seeded_db.connect() as conn:
        row = conn.execute(pii_json("""
            SELECT n.status,n.content,r.input_version FROM daily_notes n JOIN agent_reviews r ON n.id=r.daily_note_id
            WHERE n.input_id=:id AND n.child_id=:child
        """, reads=('daily_notes.content',)), dict(id=key, child=seed.CHILD)).one()
        assert row.input_version == 2 and row.status != "sent"
        assert "파도" in str(row.content) and all(s not in str(row.content) for s in ("왕관", "털실", "다른 아이"))
        assert conn.scalar(text("SELECT count(*) FROM cards WHERE subject_id=:id"), dict(id=key)) == 1


@pytest.fixture
def sent(db_client, seeded_db, teacher, monkeypatch):
    design(monkeypatch, "legacy")
    with seeded_db.begin() as conn:
        seed_notes(conn, [DAY])
    design(monkeypatch, "a")
    return hid("input", "star", DAY), hid("note", seed.CHILD, DAY)


def originals(engine, key):
    with engine.connect() as conn:
        return (conn.execute(pii_json('SELECT * FROM daily_notes WHERE input_id=:key ORDER BY id', reads=('daily_notes.content', 'daily_notes.ai_original', 'daily_notes.open_checks')), dict(key=key)).all(),
                conn.execute(pii_json('SELECT * FROM daily_note_inputs WHERE id=:key', reads=('daily_note_inputs.activities', 'daily_note_inputs.supplies', 'daily_note_inputs.child_memos', 'daily_note_inputs.activity_items')), dict(key=key)).one(),
                conn.execute(pii_json('SELECT * FROM cards WHERE subject_id=:key', reads=('cards.draft', 'cards.check_result')), dict(key=key)).one(),
                conn.scalar(text("SELECT count(*) FROM notifications")))


def test_class_correction_is_private_and_idempotent(sent, seeded_db):
    # X05. 같은 날 사진 검토와 독립적으로 새 활동만 반 전체의 정정 후보로 만든다.
    key, note = sent
    user = users.get_user(seed.TEACHER)
    before = originals(seeded_db, key)
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(lambda _: signal(user, "블록과 나뭇잎", child=None), range(2))) == [key, key]
    rows = reviews_for(user, key)
    assert len(rows) == 20
    assert all(r["kind"] == "daily_note" and r["allowed_actions"] == ["confirm"] for r in rows)
    assert {r["target"]["daily_note_id"] for r in rows} == {n.id for n in before[0]}
    one = next(r for r in rows if r["target"]["daily_note_id"] == note)
    with pytest.raises(ApiError) as exc:
        review_actions.decide(user, one["id"], ReviewDecision(action="recheck", version=1))
    assert exc.value.status == 409
    proposal = notes.revision(user, one["id"])
    assert "나뭇잎" in str(proposal["content"])
    assert all("블록" in str(notes.revision(user, row["id"])["content"]) for row in rows)
    assert originals(seeded_db, key) == before
    with seeded_db.connect() as conn:
        assert not review.active(conn, key)
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE daily_note_id=:note"), dict(note=note)) == 1
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE payload::text LIKE '%나뭇잎%'"))
    with pytest.raises(ApiError):
        notes.revision(users.get_user(seed.PARENT), one["id"])
    assert notes.send(user, NoteBatchIn(classroom_id=ROOM, note_date=DAY)) == {"sent_count": 0}
    review_actions.decide(user, one["id"], ReviewDecision(action="confirm", version=1))
    assert originals(seeded_db, key) == before
    notes.correct(user, note, NoteCorrectIn(version=proposal["version"], content=proposal["content"], reason_text="[TEST] 정정"))
    with pytest.raises(ApiError):
        notes.revision(user, one["id"])
    with seeded_db.connect() as conn:
        assert "나뭇잎" in str(conn.scalar(pii_json('SELECT content FROM daily_notes WHERE id=:id', reads=('daily_notes.content',)), dict(id=note)))


@pytest.mark.parametrize(("kind", "activity", "memo", "detail", "line", "request_id"), [
    ("medication", "옷 가게 놀이", "줄무늬 목도리를 길이별로 나눴어요.",
     dict(medication_name="콧물약", medication_dose="한 포", medication_time="점심 식후"),
     "12시 40분쯤 한 포 먹였어요.", "b9295404-eaa0-51e8-9927-b30be59a7823"),
    ("pickup", "자석 미로", "자석으로 클립을 모퉁이로 옮겼어요.",
     dict(pickup_name="보호자", pickup_time="14:00"),
     "두 시에 보호자께 인계했어요.", "9094ab34-db70-51a7-9089-d795b45b25f1"),
], ids=["N07", "N08"])
def test_revision_uses_current_evidence(sent, seeded_db, kind, activity, memo, detail, line, request_id):
    key, note = sent
    user = users.get_user(seed.TEACHER)
    with seeded_db.begin() as conn:
        record(conn, memo)
        params = dict(id=request_id, org=seed.ORG, room=ROOM, child=seed.CHILD, parent=seed.PARENT, kind=kind,
                      data=json.dumps(detail), client=str(uuid4()), at=datetime.combine(DAY, datetime.min.time(), KST),
                      teacher=user.id, result=json.dumps(dict(care_decision="complete", result_line=line)))
        conn.execute(pii_json("""
            INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,title,body,care_detail,created_at)
            VALUES (:id,:org,:room,:child,:parent,:client,:kind,:_pii_title,:_pii_body,CAST(:data AS jsonb),:at)
        """, writes={'_pii_title': 'requests.title', '_pii_body': 'requests.body', 'data': 'requests.care_detail'}, defaults={'_pii_title': '[TEST]', '_pii_body': '[TEST]'}), params)
        event_write(conn, """
            INSERT INTO events(org_id,request_id,actor_type,actor_id,action,detail,secure_detail)
            VALUES (:org,:id,'user',:teacher,'completed',CAST(:detail AS jsonb),:secure_detail)
        """, dict(params, detail=(params)['result']))
    assert signal(user, activity) == key
    row, = reviews_for(user, key)
    assert row["target"]["daily_note_id"] == note
    proposal = notes.revision(user, row["id"])
    lines = {i["key"]: i for i in proposal["content"]["items"]}
    assert lines["day"]["value"] == activity and lines["child"]["value"] == memo
    assert lines[kind]["source"]["request_id"] == request_id
    assert line in lines[kind]["value"] and "완료 표시 전" not in lines[kind]["value"]
    if kind == "medication":
        assert "콧물약 한 포" in lines[kind]["value"] and "12시 40분" in lines[kind]["value"]
    else:
        later = DAY + timedelta(days=7)
        with seeded_db.begin() as conn:
            record(conn, "손전등을 종이에 가까이 대며 그림자 크기를 비교했어요.", day=later)
            conn.execute(pii_json("""
                INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,title,body,care_detail)
                VALUES (:later,:org,:room,:child,:parent,:client,:kind,:_pii_title,:_pii_body,CAST(:data AS jsonb))
            """, writes={'_pii_title': 'requests.title', '_pii_body': 'requests.body', 'data': 'requests.care_detail'}, defaults={'_pii_title': '[TEST]', '_pii_body': '[TEST]'}), dict(params, later="00000000-0000-4000-9150-00000006000c", client=str(uuid4()),
                       data=json.dumps(dict(pickup_name="김솔", pickup_relation="외삼촌", pickup_time="16:30"))))
        new = signal(user, "손전등 그림자", day=later)
        with seeded_db.connect() as conn:
            content = str(conn.scalar(pii_json('SELECT content FROM daily_notes WHERE input_id=:id AND child_id=:child', reads=('daily_notes.content',)),
                                      dict(id=new, child=seed.CHILD)))
        assert all(s in content for s in ("그림자", "크기", "외삼촌", "4시 30분", "요청", "00000000-0000-4000-9150-00000006000c"))
        assert all(s not in content for s in ("미로", "클립", "인계했", request_id))
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_holds"))


def test_confirmed_activities_only(sent, seeded_db, monkeypatch, db_client, teacher):
    # N01. 이미 보낸 날도 사진의 얼굴 정보나 앞 판의 메모를 새 활동에 섞지 않는다.
    key, note = sent
    user = users.get_user(seed.TEACHER)
    photo = uuid4()
    with seeded_db.begin() as conn:
        conn.execute(text("""
            INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status)
            VALUES (:id,:org,:room,:teacher,:day,:path,'image/jpeg',10,:sha,'ready')
        """), dict(id=photo, org=seed.ORG, room=ROOM, teacher=user.id, day=DAY, path=f"[TEST]/{photo}.jpg", sha="a"*64))
        record(conn, "그림책을 읽었어요.")
        record(conn, "사진속친구", seed.demo_id("503"))
    item = dict(title="보드게임", text="보드게임 규칙을 정했어요.", confirmed=True,
                sources=["teacher_text", "photo"], cover_photo_id=photo, photo_ids=[photo])
    original = originals(seeded_db, key)
    design(monkeypatch, "legacy")
    with pytest.raises(ApiError) as exc:
        signal(user, items=[item])
    assert exc.value.status == 404
    for path in ("legacy", "a"):
        design(monkeypatch, path)
        response = draft(db_client, teacher, note_date=str(DAY), activities="새 활동")
        assert response.status_code == 200
        assert response.json() == dict(input_id=str(key), draft_status="succeeded", error=None)
        assert not reviews_for(user, key)
    for bad in (dict(item, confirmed=False), dict(item, cover_photo_id=uuid4())):
        with pytest.raises(ApiError) as exc:
            signal(user, items=[bad])
        assert exc.value.status == 422
    assert signal(user, items=[item]) == key
    row, = reviews_for(user, key)
    assert row["target"]["daily_note_id"] == note
    content = str(notes.revision(user, row["id"])["content"])
    assert all(s in content for s in ("보드게임", "규칙", "그림책"))
    assert all(s not in content for s in ("사진속친구", str(photo), "블록"))
    assert originals(seeded_db, key) == original
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE daily_records SET deleted_at=now() WHERE child_id=:child"), dict(child=seed.CHILD))
    design(monkeypatch, "legacy")
    assert "그림책" not in str(notes.revision(user, row["id"]))
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                     dict(room=seed.CLASS_SUN, child=seed.CHILD))
    with pytest.raises(ApiError):
        notes.revision(user, row["id"])


def test_cannot_signal_for_other_child_or_class(sent, seeded_db):
    key, _ = sent
    for actor, child in ((seed.PARENT, seed.CHILD), (seed.TEACHER_OTHER, seed.CHILD),
                         (seed.TEACHER, seed.CHILD_OTHER), (seed.DIRECTOR, None)):
        with pytest.raises(ApiError):
            signal(users.get_user(actor), "돌멩이", child=child)
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE source_id=:id"), dict(id=str(key)))


def test_revision_lifetime_and_redelivery(sent, seeded_db, alembic_config):
    from alembic import command

    key, note = sent
    user = users.get_user(seed.TEACHER)
    signal(user, "한지")
    first, = reviews_for(user, key)
    signal(user, "종이", seed.demo_id("503"))
    signal(user, "한지")
    assert {notes.revision(user, r["id"])["content"]["items"][0]["value"]
            for r in reviews_for(user, key)} == {"한지", "종이"}
    with pytest.raises(RuntimeError, match="정정 후보"):
        command.downgrade(alembic_config, "0038")
    assert notes.revision(user, first["id"])["daily_note_id"] == note
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM agent_reviews WHERE daily_note_id=:note"), dict(note=note))
        assert conn.scalar(text("SELECT count(*) FROM daily_note_revisions")) == 1
        conn.execute(text("DELETE FROM agent_reviews WHERE daily_note_id IS NOT NULL"))
        assert not conn.scalar(text("SELECT count(*) FROM daily_note_revisions"))
    command.downgrade(alembic_config, "0038")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('daily_note_revisions')")) is None
        assert conn.scalar(text("SELECT status FROM daily_notes WHERE id=:id"), dict(id=note)) == "sent"
    command.upgrade(alembic_config, "head")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT to_regclass('daily_note_revisions')"))


def test_observation_only_can_be_completed_for_the_rest_of_the_class(db_client, seeded_db, teacher, monkeypatch):
    design(monkeypatch, "a")
    user = users.get_user(seed.TEACHER)
    with seeded_db.begin() as conn:
        record(conn, "열매를 세었어요.")
    key = signal(user)
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_holds"))
        assert conn.scalars(text("SELECT child_id FROM daily_notes WHERE input_id=:key"), dict(key=key)).all() == [seed.CHILD]
    response = draft(db_client, teacher, note_date=str(DAY), activities="도토리 찾기", supplies="")
    assert response.status_code == 202
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM daily_notes WHERE input_id=:key"), dict(key=key)) == 20
        assert sum('열매' in str(content) for content in conn.scalars(pii_json("""
            SELECT content FROM daily_notes WHERE input_id=:key
        """, reads=("daily_notes.content",)), dict(key=key))) == 1
        assert not conn.scalar(text("SELECT count(*) FROM daily_notes WHERE input_id=:key AND status='sent'"), dict(key=key))
