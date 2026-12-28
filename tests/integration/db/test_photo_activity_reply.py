"""[TEST] 선생님이 확인한 사진과 활동만 보호자 답변 근거로 쓴다."""

from dataclasses import replace
from types import SimpleNamespace
from datetime import datetime
import json
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.core import users
from app.core.auth import issue_token
from app.mock import seed
from app.modules.daily_notes import ports as notes
from app.modules.documents import embedding, reply_service as reply
from app.modules.memories import saved_answers
from app.modules.orchestration.interfaces import Scope
from app.modules.requests import commands
from tests.integration.db.test_a_reply import model, run as run_reply, start
from tests.integration.db.test_a_sources import upload as upload_document

DAY = datetime.now(KST).date()
ORG = seed.ORG
ROOM = seed.CLASS_STAR
PARENT = Scope(ORG, ROOM, seed.PARENT, DAY, guardian_id=seed.PARENT, child_id=seed.CHILD,
               teacher_id=seed.TEACHER)


@pytest.fixture
def photos(seeded_db):
    def add(*, confirmed=True, child=seed.CHILD):
        photo_id = uuid4()
        with seeded_db.begin() as conn:
            conn.execute(text("""INSERT INTO class_photos
                (id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status,created_at)
                VALUES (:id,:org,:room,:teacher,:day,:path,'image/jpeg',1,:sha,'ready',now())"""),
                dict(id=photo_id, org=ORG, room=ROOM, teacher=seed.TEACHER, day=DAY,
                     path=f"[TEST]/{photo_id}.jpg", sha="0" * 64))
            conn.execute(text("""INSERT INTO class_photo_faces
                (org_id,photo_id,box,det,decision,child_id,decided_by,decided_at)
                VALUES (:org,:photo,'[1,2,3,4]',1,'auto',:child,:by,:at)"""),
                dict(org=ORG, photo=photo_id, child=child, by=seed.TEACHER if confirmed else None,
                     at=datetime.now(KST) if confirmed else None))
        return photo_id
    return add


def add_activity(seeded_db, *photo_ids, text_body="[TEST] 탑을 쌓았어요.", confirmed=True):
    bodies = text_body if isinstance(text_body, list) else [text_body]
    with seeded_db.begin() as conn:
        conn.execute(text("""INSERT INTO daily_note_inputs
            (org_id,classroom_id,note_date,activities,author_id,activity_items)
            VALUES (:org,:room,:day,'',:teacher,CAST(:items AS jsonb))"""),
            dict(org=ORG, room=ROOM, day=DAY, teacher=seed.TEACHER, items=json.dumps([
                {"title": "[TEST] 쌓기 놀이", "text": body, "photo_ids": [str(pid) for pid in photo_ids],
                 "cover_photo_id": None, "confirmed": confirmed} for body in bodies
            ])))


def add_sent_note(seeded_db):
    with seeded_db.begin() as conn:
        input_id = conn.scalar(text("""SELECT id FROM daily_note_inputs
            WHERE org_id=:org AND classroom_id=:room AND note_date=:day"""), dict(org=ORG, room=ROOM, day=DAY))
        note_id = conn.scalar(text("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,content,
            confirmed_by,confirmed_at,sent_at) VALUES (:org,:input,:child,:day,'sent',
            '{"items":[{"value":"[TEST] 탑을 쌓았어요."}]}',:teacher,now(),now()) RETURNING id"""),
            dict(org=ORG, input=input_id, child=seed.CHILD, day=DAY, teacher=seed.TEACHER))
    return note_id


def test_confirmed_photo_activity_becomes_evidence(seeded_db, photos):
    photo_id = photos()
    add_activity(seeded_db, photo_id)
    with seeded_db.begin() as conn:
        chunks = notes.photo_activities(conn, ORG, PARENT, DAY)
    assert len(chunks) == 1 and chunks[0]["source"] == "photo_activity"
    assert chunks[0]["content"] == "[TEST] 탑을 쌓았어요." and chunks[0]["photo_id"] == str(photo_id)


def test_unconfirmed_photo_or_activity_is_not_evidence(seeded_db, photos):
    photo_id = photos(confirmed=False)
    add_activity(seeded_db, photo_id)
    with seeded_db.begin() as conn:
        assert notes.photo_activities(conn, ORG, PARENT, DAY) == []
    confirmed = photos()
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM daily_note_inputs WHERE org_id=:org AND note_date=:day"),
                     dict(org=ORG, day=DAY))
    add_activity(seeded_db, confirmed, text_body="[TEST] 확인하지 않은 활동", confirmed=False)
    with seeded_db.begin() as conn:
        assert notes.photo_activities(conn, ORG, PARENT, DAY) == []


def test_other_child_photo_is_not_evidence(seeded_db, photos):
    photo_id = photos(child=seed.CHILD_OTHER)
    add_activity(seeded_db, photo_id)
    with seeded_db.begin() as conn:
        assert notes.photo_activities(conn, ORG, PARENT, DAY) == []


def test_activity_masks_other_child_name(seeded_db, photos):
    photo_id = photos()
    name = "바다"
    add_activity(seeded_db, photo_id, text_body=f"[TEST] {name}와 탑을 쌓았어요.")
    with seeded_db.begin() as conn:
        chunks = notes.photo_activities(conn, ORG, PARENT, DAY)
    assert len(chunks) == 1 and name not in chunks[0]["content"]


def test_same_activity_photos_make_one_chunk(seeded_db, photos):
    first, second = photos(), photos()
    add_activity(seeded_db, first, second)
    with seeded_db.begin() as conn:
        chunks = notes.photo_activities(conn, ORG, PARENT, DAY)
    assert len(chunks) == 1
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM daily_note_inputs WHERE org_id=:org AND note_date=:day"),
                     dict(org=ORG, day=DAY))
    add_activity(seeded_db, first, second, text_body=["[TEST] 첫 활동", "[TEST] 다른 활동"])
    with seeded_db.begin() as conn:
        chunks = notes.photo_activities(conn, ORG, PARENT, DAY)
    assert len(chunks) == 2 and len({c["photo_id"] for c in chunks}) == 2


def test_photo_activity_requires_guardian_and_teacher(seeded_db, photos):
    photo_id = photos()
    add_activity(seeded_db, photo_id)
    with seeded_db.begin() as conn:
        with pytest.raises(PermissionError):
            notes.confirmed_photos(conn, ORG, replace(PARENT, guardian_id=seed.CHILD_OTHER), DAY)
        assert notes.confirmed_photos(conn, ORG, replace(PARENT, teacher_id=None), DAY) == []


def test_photo_activity_ignores_teacher_no_longer_assigned(seeded_db, photos):
    photo_id = photos()
    add_activity(seeded_db, photo_id)
    with seeded_db.begin() as conn:
        assert notes.confirmed_photos(conn, ORG, replace(PARENT, teacher_id=seed.TEACHER_OTHER), DAY) == []


def run(engine, rid):
    """접수 AI가 고른 구절과 날짜를 넣고 실제 회신·저장 경로를 검증해요."""
    def plan(system, user):
        q = json.loads(user)["body"]
        reads = [dict(tool=name, quote=q, args={"date": str(DAY)}) for name in ("photo_activities", "child_records")]
        return dict(intent="ask", child_info=None, risk_level="normal", urgency="normal", out_of_scope_kind=None,
                    items=[dict(quote=q, work_type="inquiry", child_info=None)], care_sources=reads)
    return run_reply(engine, rid, SimpleNamespace(json=plan))


def test_photo_activity_drafts_reply_without_sent_note(seeded_db, photos, monkeypatch):
    photo_id = photos()
    add_activity(seeded_db, photo_id)
    seen = []

    def write(data):
        chunk, = [c for c in data["chunks"] if c["source"] == "photo_activity"]
        seen.append(chunk)
        citation = {k: chunk[k] for k in ("chunk_id", "source", "photo_id", "activity_date", "quote")}
        return {"text": "반에서 탑을 쌓았어요.", "evidence": [citation], "no_evidence": False, "conflict": False}

    model(monkeypatch, write)
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 하루 어땠나요?")
    result, = run(seeded_db, rid)
    card, = result.cards
    assert seen and card.payload["evidence"][0]["photo_id"] == str(photo_id)
    assert not card.payload["no_evidence"] and len(result.cards) == 1
    with seeded_db.connect() as conn:
        assert len(commands.messages(conn, ORG, rid)) == 1
        saved = conn.execute(text("SELECT draft FROM cards WHERE request_id=:rid AND kind='reply_draft'"),
                             dict(rid=rid)).scalar_one()
        assert saved["photo_evidence"][0]["photo_id"] == str(photo_id)


def test_photo_activity_and_record_are_both_candidates(seeded_db, photos, monkeypatch):
    photo_id = photos()
    add_activity(seeded_db, photo_id)
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 하루 어땠나요?")
        conn.execute(text("""INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,'[TEST] 블록을 살펴봤어요.',:teacher)"""),
            dict(org=ORG, room=ROOM, child=seed.CHILD, day=DAY, teacher=seed.TEACHER))
    seen = []

    def write(data):
        seen.extend(c["source"] for c in data["chunks"] if c.get("source") in ("photo_activity", "daily_record"))
        return {"text": "확인할게요.", "evidence": [], "no_evidence": True, "conflict": False}

    model(monkeypatch, write)
    run(seeded_db, rid)
    assert "photo_activity" in seen and "daily_record" in seen


def test_document_question_has_no_photo_activity(seeded_db, photos, monkeypatch):
    photo_id = photos()
    add_activity(seeded_db, photo_id)
    seen = []
    model(monkeypatch, lambda data: seen.extend(c["source"] for c in data["chunks"]) or {
        "text": "확인할게요.", "evidence": [], "no_evidence": True, "conflict": False})
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 소풍 준비물 알려 주세요.")
    run_reply(seeded_db, rid)
    assert "photo_activity" not in seen


def test_confirmed_photo_without_activity_tells_teacher(seeded_db, photos, monkeypatch):
    photo_id = photos()
    model(monkeypatch, lambda _: {"text": "자료가 없어요.", "evidence": [], "no_evidence": True, "conflict": False})
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 하루 어땠나요?")
    result, = run(seeded_db, rid)
    assert "사진이 1장 있어요" in result.cards[0].payload.get("teacher_note", "")
    photos(confirmed=False)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE class_photos SET status='removed' WHERE org_id=:org AND id=:id"),
                     dict(org=ORG, id=photo_id))
        conn.execute(text("DELETE FROM daily_note_inputs WHERE org_id=:org AND note_date=:day"),
                     dict(org=ORG, day=DAY))
    model(monkeypatch, lambda _: {"text": "자료가 없어요.", "evidence": [], "no_evidence": True, "conflict": False})
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 하루 어땠나요?")
    result, = run(seeded_db, rid)
    assert "사진이" not in result.cards[0].payload.get("teacher_note", "")


def test_photo_teacher_note_keeps_full_photo_instruction(seeded_db, photos, monkeypatch):
    photos()
    with seeded_db.begin() as conn:
        conn.execute(text("""INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,'[TEST] 기록을 확인했어요.',:teacher)"""),
            dict(org=ORG, room=ROOM, child=seed.CHILD, day=DAY, teacher=seed.TEACHER))
    model(monkeypatch, lambda _: {"text": "자료가 없어요.", "evidence": [], "no_evidence": True,
                                  "conflict": False, "teacher_note": "앞글 " * 120})
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 하루 어땠나요?")
    result, = run(seeded_db, rid)
    note = result.cards[0].payload["teacher_note"]
    assert len(note) <= 300 and note.endswith("선생님이 확인한 이 아이 사진이 1장 있어요. 사진을 보고 답을 써 주세요.")


def test_sent_note_keeps_photo_activity_out(seeded_db, photos, monkeypatch):
    photo_id = photos()
    add_activity(seeded_db, photo_id)
    add_sent_note(seeded_db)
    seen = []
    model(monkeypatch, lambda data: seen.extend(c["source"] for c in data["chunks"]) or {
        "text": "확인할게요.", "evidence": [], "no_evidence": True, "conflict": False})
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 하루 어땠나요?")
    run(seeded_db, rid)
    assert "photo_activity" not in seen


def test_photo_removed_while_drafting_drops_reply(seeded_db, photos, monkeypatch):
    photo_id = photos()
    add_activity(seeded_db, photo_id)

    def write(data):
        chunk, = [c for c in data["chunks"] if c["source"] == "photo_activity"]
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE class_photos SET status='removed' WHERE org_id=:org AND id=:id"),
                         dict(org=ORG, id=photo_id))
        return {"text": "반에서 탑을 쌓았어요.", "evidence": [{k: chunk[k] for k in
                ("chunk_id", "source", "photo_id", "activity_date", "quote")}],
                "no_evidence": False, "conflict": False}

    model(monkeypatch, write)
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 하루 어땠나요?")
    result, = run(seeded_db, rid)
    assert [hold.code for hold in result.holds] == ["H3"]
    assert result.cards[0].payload["text"] == "" and not result.cards[0].payload["evidence"]


def test_note_sent_while_drafting_keeps_photo_reply(seeded_db, photos, monkeypatch):
    photo_id = photos()
    add_activity(seeded_db, photo_id)

    def write(data):
        chunk, = [c for c in data["chunks"] if c["source"] == "photo_activity"]
        add_sent_note(seeded_db)
        return {"text": "반에서 탑을 쌓았어요.", "evidence": [{k: chunk[k] for k in
                ("chunk_id", "source", "photo_id", "activity_date", "quote")}],
                "no_evidence": False, "conflict": False}

    model(monkeypatch, write)
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 하루 어땠나요?")
    result, = run(seeded_db, rid)
    assert result.cards[0].payload["evidence"][0]["photo_id"] == str(photo_id)


def test_photo_reply_survives_edit_and_is_not_saved_answer(db_client, seeded_db, photos, monkeypatch):
    photo_id = photos()
    add_activity(seeded_db, photo_id)

    def write(data):
        photo, = [c for c in data["chunks"] if c["source"] == "photo_activity"]
        return {"text": "반에서 탑 쌓기를 했어요.", "evidence": [
            {k: photo[k] for k in ("chunk_id", "source", "photo_id", "activity_date", "quote")}],
            "no_evidence": False, "conflict": False}

    model(monkeypatch, write)
    with seeded_db.begin() as conn:
        rid = start(conn, body="[TEST] 오늘 하루 어땠나요?")
    result, = run(seeded_db, rid)
    assert result.cards
    with seeded_db.begin() as conn:
        stored = conn.execute(text("SELECT * FROM cards WHERE request_id=:rid AND kind='reply_draft'"),
                              dict(rid=rid)).mappings().one()
        old_card = dict(stored)
        old_card["draft"] = dict(stored["draft"])
    upload_document("[TEST] 탑 쌓기는 반 공통 활동입니다.", rooms=(ROOM,), kind="notice", visibility="all")
    with seeded_db.begin() as conn:
        doc_chunk = conn.execute(text("""SELECT ch.id,ch.content FROM document_chunks ch
            JOIN documents d ON d.id=ch.document_id WHERE d.org_id=:org AND d.title LIKE '[TEST]%'
            ORDER BY d.created_at DESC LIMIT 1"""), dict(org=ORG)).mappings().one()
        conn.execute(text("""INSERT INTO card_evidence(org_id,card_id,rank,chunk_id,quote,score)
            VALUES (:org,:card,1,:chunk,'탑 쌓기는 반 공통 활동입니다.',1.0)"""),
            dict(org=ORG, card=old_card["id"], chunk=doc_chunk["id"]))
    headers = {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}
    response = db_client.post(f"/api/v1/cards/{old_card['id']}/decisions", headers=headers,
                              json={"version": old_card["version"], "decision": "edit_approve",
                                    "edited_content": {"text": "[TEST] 반에서 함께 탑을 쌓았어요."}})
    assert response.status_code == 200, response.text
    detail = db_client.get(f"/api/v1/cards/{old_card['id']}", headers=headers).json()
    assert detail["card"]["draft"]["photo_evidence"][0]["photo_id"] == str(photo_id)
    assert any(e["location"] == "사진 속 활동" for e in detail["evidence"])
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, ORG, rid)
        assert conn.scalar(text("SELECT count(*) FROM saved_answers WHERE source_card_id=:id"),
                           dict(id=old_card["id"])) == 0
    monkeypatch.setattr(embedding, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "embed", lambda _: [[0.0] * 1024])
    user = users.get_user(seed.TEACHER)
    saved_answers.remember_answer(user, old_card, req, {"text": "[TEST] 수정 답변"})
    with seeded_db.begin() as conn:
        assert conn.scalar(text("SELECT count(*) FROM saved_answers WHERE source_card_id=:id"),
                           dict(id=old_card["id"])) == 0
    no_photo = dict(old_card, draft={k: v for k, v in old_card["draft"].items() if k != "photo_evidence"})
    saved_answers.remember_answer(user, no_photo, req, {"text": "[TEST] 수정 답변"})
    with seeded_db.begin() as conn:
        assert conn.scalar(text("SELECT count(*) FROM saved_answers WHERE source_card_id=:id"),
                           dict(id=old_card["id"])) == 1
