"""[TEST] 활동이 비거나 이미 발송한 날의 마감 신호와 교사 검토."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text

from app.api.schemas.actions import NoteBatchIn, NoteCorrectIn, NoteDraftIn
from app.api.schemas.agent_reviews import ReviewDecision
from agents.llm import ModelError
from app.core import db, users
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
    conn.execute(text("""
        INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id,deleted_at)
        VALUES (:org,:room,:child,:day,:memo,:teacher,:removed)
    """), dict(org=seed.ORG, room=ROOM, child=child, day=day, memo=memo, teacher=seed.TEACHER,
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
        row = conn.execute(text("""
            SELECT r.kind,r.child_id,r.payload,d.status,h.code FROM agent_reviews r
            JOIN agent_dispatch d ON r.dispatch_id=d.id JOIN agent_holds h ON h.dispatch_id=d.id
            WHERE r.incident_id=:id
        """), dict(id=key)).one()
        assert (row.kind, row.child_id, row.status, row.code) == ("needs_info", seed.CHILD, "held", "H5")
        assert "활동" in row.payload["text"] and "확인" in row.payload["text"]
        assert not conn.scalar(text("SELECT count(*) FROM daily_notes WHERE input_id=:id"), dict(id=key))
    response = draft(db_client, teacher, note_date=str(DAY), activities="큰 천으로 파도를 만들었어요.", supplies="")
    assert response.status_code == 202 and response.json()["input_id"] == str(key)
    assert signal(user, "다른 활동") == key
    assert not reviews_for(user, key)
    with seeded_db.connect() as conn:
        row = conn.execute(text("""
            SELECT n.status,n.content,r.input_version FROM daily_notes n JOIN agent_reviews r ON n.id=r.daily_note_id
            WHERE n.input_id=:id AND n.child_id=:child
        """), dict(id=key, child=seed.CHILD)).one()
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
        return (conn.execute(text("SELECT * FROM daily_notes WHERE input_id=:key ORDER BY id"), dict(key=key)).all(),
                conn.execute(text("SELECT * FROM daily_note_inputs WHERE id=:key"), dict(key=key)).one(),
                conn.execute(text("SELECT * FROM cards WHERE subject_id=:key"), dict(key=key)).one(),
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
        assert "나뭇잎" in str(conn.scalar(text("SELECT content FROM daily_notes WHERE id=:id"), dict(id=note)))


def test_revision_keeps_sent_content_and_appends_activity(sent, seeded_db):
    key, note = sent
    user = users.get_user(seed.TEACHER)
    with seeded_db.connect() as conn:
        sent_content = conn.scalar(text("SELECT content FROM daily_notes WHERE id=:id"), dict(id=note))
    expected = {"items": [dict(line) for line in sent_content["items"]]}
    day = next((line for line in expected["items"] if line["key"] == "day"), None)
    if day:
        day["value"] += "\n[TEST] 나중에 더한 활동"
    else:
        expected["items"].append(dict(key="day", label="오늘 하루", value="[TEST] 나중에 더한 활동",
                                      source={"type": "teacher_input"}))
    signal(user, "[TEST] 나중에 더한 활동", child=seed.CHILD)
    row, = reviews_for(user, key)
    proposal = notes.revision(user, row["id"])
    assert proposal["content"] == expected


def test_revision_adds_day_when_sent_content_has_no_day(sent, seeded_db):
    key, note = sent
    user = users.get_user(seed.TEACHER)
    content = {"items": [
        dict(key="meal", label="식사", value="[TEST] 점심", source={"type": "teacher_input"}),
        dict(key="supplies", label="준비물", value="[TEST] 물통", source={"type": "teacher_input"}),
    ]}
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE daily_notes SET content=CAST(:content AS jsonb) WHERE id=:id"),
                     dict(content=json.dumps(content), id=note))
    signal(user, "[TEST] 하루 활동", child=seed.CHILD)
    row, = reviews_for(user, key)
    proposal = notes.revision(user, row["id"])
    assert proposal["content"]["items"] == [
        dict(key="day", label="오늘 하루", value="[TEST] 하루 활동", source={"type": "teacher_input"}),
        *content["items"],
    ]
    notes.correct(user, note, NoteCorrectIn(version=proposal["version"], content=proposal["content"],
                                            reason_text="[TEST] 정정"))
    with seeded_db.connect() as conn:
        saved = conn.scalar(text("SELECT content FROM daily_notes WHERE id=:id"), dict(id=note))
    assert [line["key"] for line in saved["items"]].count("supplies") == 1


def test_repeated_revision_appends_after_prior_correction(sent, seeded_db):
    key, note = sent
    user = users.get_user(seed.TEACHER)
    with seeded_db.connect() as conn:
        sent_content = conn.scalar(text("SELECT content FROM daily_notes WHERE id=:id"), dict(id=note))
    signal(user, "[TEST] 첫 추가 활동", child=seed.CHILD)
    first, = reviews_for(user, key)
    first_proposal = notes.revision(user, first["id"])
    notes.correct(user, note, NoteCorrectIn(version=first_proposal["version"], content=first_proposal["content"],
                                            reason_text="[TEST] 첫 정정"))
    signal(user, "[TEST] 두 번째 추가 활동", child=seed.CHILD)
    second = next(row for row in reviews_for(user, key) if row["id"] != first["id"])
    proposal = notes.revision(user, second["id"])
    day = next(line["value"] for line in proposal["content"]["items"] if line["key"] == "day")
    original = next(line["value"] for line in sent_content["items"] if line["key"] == "day")
    assert day == f"{original}\n[TEST] 첫 추가 활동\n[TEST] 두 번째 추가 활동"


class NameAI:
    """다른 아이 이름과 글자가 겹친 문장만 받아 예/아니요로 답하는 가짜예요. 부를 때 DB 연결을 쥐고 있으면 안 돼요."""

    def __init__(self, answer, during=lambda: None):
        self.answer, self.during, self.sent = answer, during, []

    def json(self, system, user):
        assert db.get_engine().pool.checkedout() == 0
        self.sent.append(json.loads(user))
        self.during()
        if isinstance(self.answer, Exception):
            raise self.answer
        return {"answers": [{"no": row["no"], "answer": self.answer} for row in self.sent[-1]["sentences"]]}


def names_ai(monkeypatch, *args):
    model = NameAI(*args)
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_, **__: model)
    return model


@pytest.fixture
def names(sent, seeded_db):
    with seeded_db.connect() as conn:
        return conn.scalars(text("SELECT display_name FROM children WHERE classroom_id=:room "
                                 "AND withdrawn_at IS NULL ORDER BY id"), dict(room=ROOM)).all()


def unsaved(engine, key):
    with engine.connect() as conn:
        return not conn.scalar(text("SELECT count(*) FROM daily_note_revisions WHERE org_id=:org AND note_id IN "
                                    "(SELECT id FROM daily_notes WHERE input_id=:key)"), dict(org=seed.ORG, key=key)) \
            and not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE source_kind='daily_note_revision' "
                                     "AND source_id=:key"), dict(key=str(key)))


@pytest.mark.parametrize("child", [None, seed.CHILD])
def test_revision_asks_only_the_sentence_that_looks_like_a_name(sent, seeded_db, names, monkeypatch, child):
    key, _ = sent
    user, other = users.get_user(seed.TEACHER), names[1]
    model = names_ai(monkeypatch, False)
    assert signal(user, f"[TEST] 블록 놀이를 했어요. {other}이 붉게 물든 하늘을 봤어요.", child=child) == key
    data, = model.sent
    assert len(data["sentences"]) == 1 and other not in str(data) and "[가림1]" in data["sentences"][0]["text"]
    assert not unsaved(seeded_db, key)


@pytest.mark.parametrize("answer, message", [
    (True, "다른 아이 이야기가 들어 있어요. 그 부분을 빼고 다시 적어 주세요."),
    (None, "다른 아이 이름일 수 있는 말이 있어요. 그 말을 바꿔 적어 주세요."),
    (ModelError("[TEST]"), "다른 아이 이름인지 확인하지 못했어요. 잠시 뒤 다시 눌러 주세요.")])
def test_revision_with_another_child_or_no_answer_saves_nothing(sent, seeded_db, names, monkeypatch, answer, message):
    key, _ = sent
    user, other = users.get_user(seed.TEACHER), names[1]
    names_ai(monkeypatch, answer)
    with pytest.raises(ApiError) as exc:
        signal(user, f"[TEST] {other}가 블록 놀이를 했어요.", child=None)
    assert exc.value.status == 422 and exc.value.code == "VALIDATION_FAILED" and message == exc.value.message and other not in exc.value.message
    assert unsaved(seeded_db, key)


def test_revision_without_name_letters_asks_nothing(sent, names, monkeypatch):
    key, _ = sent
    user = users.get_user(seed.TEACHER)
    model = names_ai(monkeypatch, True)
    assert signal(user, f"[TEST] {names[0]}가 블록 놀이를 했어요.", child=seed.CHILD) == key  # 이 아이 이름은 다른 아이가 아니다
    assert model.sent == []


@pytest.mark.parametrize("changed", ["note", "roster"])
def test_revision_is_refused_when_note_or_roster_changed_while_asking(sent, seeded_db, names, monkeypatch, changed):
    key, note = sent
    user, other = users.get_user(seed.TEACHER), names[1]

    def change():
        with seeded_db.begin() as conn:
            if changed == "note":
                conn.execute(text("UPDATE daily_notes SET version=version+1 WHERE id=:id"), dict(id=note))
            else:
                conn.execute(text("INSERT INTO children(org_id,classroom_id,display_name) VALUES (:org,:room,'[TEST] 새 아이')"),
                             dict(org=seed.ORG, room=ROOM))

    names_ai(monkeypatch, False, change)
    with pytest.raises(ApiError) as exc:
        signal(user, f"[TEST] {other}이 붉게 물들었어요.", child=seed.CHILD)
    assert exc.value.status == 422 and "바뀌었어요" in exc.value.message
    assert unsaved(seeded_db, key)


@pytest.mark.parametrize(("kind", "activity", "memo", "detail", "line", "request_id"), [
    ("medication", "옷 가게 놀이", "줄무늬 목도리를 길이별로 나눴어요.",
     dict(medication_name="콧물약", medication_dose="한 포", medication_time="점심 식후"),
     "12시 40분쯤 한 포 먹였어요.", "b9295404-eaa0-51e8-9927-b30be59a7823"),
    ("pickup", "자석 미로", "자석으로 클립을 모퉁이로 옮겼어요.",
     dict(pickup_name="보호자", pickup_time="14:00"),
     "두 시에 보호자께 인계했어요.", "9094ab34-db70-51a7-9089-d795b45b25f1"),
], ids=["N07", "N08"])
def test_revision_preserves_sent_content_after_new_evidence(sent, seeded_db, kind, activity, memo, detail, line, request_id):
    key, note = sent
    user = users.get_user(seed.TEACHER)
    with seeded_db.begin() as conn:
        record(conn, memo)
        params = dict(id=request_id, org=seed.ORG, room=ROOM, child=seed.CHILD, parent=seed.PARENT, kind=kind,
                      data=json.dumps(detail), client=str(uuid4()), at=datetime.combine(DAY, datetime.min.time(), KST),
                      teacher=user.id, result=json.dumps(dict(care_decision="complete", result_line=line)))
        conn.execute(text("""
            INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,title,body,care_detail,created_at)
            VALUES (:id,:org,:room,:child,:parent,:client,:kind,'[TEST]','[TEST]',CAST(:data AS jsonb),:at)
        """), params)
        conn.execute(text("""
            INSERT INTO events(org_id,request_id,actor_type,actor_id,action,detail)
            VALUES (:org,:id,'user',:teacher,'completed',CAST(:result AS jsonb))
        """), params)
        sent_content = conn.scalar(text("SELECT content FROM daily_notes WHERE id=:id"), dict(id=note))
        sent_content["items"].extend([
            dict(key=kind, label="투약" if kind == "medication" else "귀가", value=line,
                 source={"type": "request", "request_id": request_id}),
            dict(key="child", label="아이 메모", value="[TEST] 사진으로 확인한 아이 활동",
                 source={"type": "photo", "photo_id": str(uuid4())}),
        ])
        conn.execute(text("UPDATE daily_notes SET content=CAST(:content AS jsonb) WHERE id=:id"),
                     dict(content=json.dumps(sent_content), id=note))
    assert signal(user, activity) == key
    row, = reviews_for(user, key)
    assert row["target"]["daily_note_id"] == note
    proposal = notes.revision(user, row["id"])
    expected = {"items": [dict(item) for item in sent_content["items"]]}
    day_line = next(item for item in expected["items"] if item["key"] == "day")
    day_line["value"] += "\n" + activity
    assert proposal["content"] == expected
    assert memo not in str(proposal["content"])
    assert any(item["source"].get("request_id") == request_id for item in proposal["content"]["items"])
    assert any(item["source"].get("type") == "photo" for item in proposal["content"]["items"])
    notes.correct(user, note, NoteCorrectIn(version=proposal["version"], content=proposal["content"],
                                            reason_text="[TEST] 정정"))
    with seeded_db.connect() as conn:
        corrected = conn.scalar(text("SELECT content FROM daily_notes WHERE id=:id"), dict(id=note))
    assert corrected == expected
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_holds"))


def test_later_day_note_uses_only_that_day_evidence(sent, seeded_db):
    user = users.get_user(seed.TEACHER)
    later = DAY + timedelta(days=7)
    request_id = "00000000-0000-4000-9150-00000006000c"
    with seeded_db.begin() as conn:
        record(conn, "손전등을 종이에 가까이 대며 그림자 크기를 비교했어요.", day=later)
        conn.execute(text("""
            INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,title,body,care_detail)
            VALUES (:id,:org,:room,:child,:parent,:client,'pickup','[TEST]','[TEST]',CAST(:data AS jsonb))
        """), dict(id=request_id, org=seed.ORG, room=ROOM, child=seed.CHILD, parent=seed.PARENT,
                   client=str(uuid4()), data=json.dumps(dict(pickup_name="김솔", pickup_relation="외삼촌",
                                                             pickup_time="16:30"))))
    new = signal(user, "손전등 그림자", day=later)
    with seeded_db.connect() as conn:
        content = str(conn.scalar(text("SELECT content FROM daily_notes WHERE input_id=:id AND child_id=:child"),
                                  dict(id=new, child=seed.CHILD)))
    assert all(s in content for s in ("그림자", "크기", "외삼촌", "4시 30분", "요청", request_id))
    assert all(s not in content for s in ("미로", "클립", "인계했", "9094ab34-db70-51a7-9089-d795b45b25f1"))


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
    content = notes.revision(user, row["id"])["content"]
    # 보낸 글은 그대로 두고 '오늘 하루' 끝에 새 활동만 붙여요. 보낸 글은 날마다 달라 '블록'이 들어 있을 수 있어요.
    sent_items = next(r.content for r in original[0] if r.id == note)["items"]
    sent_day = next((line["value"] for line in sent_items if line["key"] == "day"), None)
    day = next(line["value"] for line in content["items"] if line["key"] == "day")
    added = day.removeprefix(sent_day + "\n") if sent_day else day
    assert [line for line in content["items"] if line["key"] != "day"] == [l for l in sent_items if l["key"] != "day"]
    assert added != day or not sent_day
    assert "보드게임" in added and "규칙" in added
    assert all(s not in str(content) for s in ("그림책", "사진속친구", str(photo))) and "블록" not in added
    assert originals(seeded_db, key) == original
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE daily_records SET deleted_at=now() WHERE child_id=:child"), dict(child=seed.CHILD))
    design(monkeypatch, "legacy")
    assert notes.revision(user, row["id"])["content"] == content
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
    values = [next(line["value"] for line in notes.revision(user, r["id"])["content"]["items"]
                   if line["key"] == "day") for r in reviews_for(user, key)]
    assert any(value.endswith("\n한지") for value in values)
    assert any(value.endswith("\n종이") for value in values)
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
        assert conn.scalar(text("""
            SELECT count(*) FROM daily_notes WHERE input_id=:key AND content::text LIKE '%열매%'
        """), dict(key=key)) == 1
        assert not conn.scalar(text("SELECT count(*) FROM daily_notes WHERE input_id=:key AND status='sent'"), dict(key=key))
