"""[TEST] 반 이동과 경로 전환이 마감·답장·사진 복구에 미치는 영향."""

from db.seeds.pii import seed_text


from unittest.mock import Mock

from sqlalchemy import text

from app.core import class_photos as rules, media, users
from app.core.constants import CONSENT_VERSION
from app.mock import seed
from app.modules.daily_notes import notes, review
from app.modules.daily_notes.day_close_tools import DayCloseToolbox
from app.modules.photos import class_photos
from tests.integration.db.test_pr2fix_b import DAY, analyze, design, revoke, teacher as teacher, upload


def test_day_close_ready_count_can_exceed_sendable_count_after_transfer(teacher, monkeypatch, seeded_db):
    photo_ids = [upload(teacher) for _ in range(2)]
    for photo_id in photo_ids:
        face, = analyze(monkeypatch, teacher, photo_id, seed.CHILD)
        class_photos.assign(teacher, photo_id, face["id"], seed.CHILD)
    box = DayCloseToolbox(teacher, seed.CLASS_STAR, DAY, None)
    assert box.snapshot()["ready_count"] == 2
    assert box._ready_photo_ids() == photo_ids
    with seeded_db.begin() as conn:
        assert conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                            dict(room=seed.CLASS_SUN, child=seed.CHILD)).rowcount == 1
    suggest = Mock(return_value={"activities": []})
    monkeypatch.setattr(notes, "suggest_activities", suggest)
    assert box.snapshot()["ready_count"] == 2
    sendable = box._ready_photo_ids()
    result = box.call("suggest_activities")
    if hasattr(rules, "can_send_to_ai"):
        # 전송 동의를 검사하는 판에서는 교사가 확인한 얼굴도 현재 반에 속해야 해요.
        assert sendable == []
        assert not result["ok"] and result["error"]["code"] == "INVALID_STATE", result
        suggest.assert_not_called()
    else:
        assert sendable == photo_ids
        assert result["ok"], result
        suggest.assert_called_once()
        assert suggest.call_args.args[2].photo_ids == photo_ids
    design(monkeypatch, "a")
    assert box.snapshot()["ready_count"] == 0
    assert not box._ready_photo_ids()


def test_mixed_page_keeps_legacy_replies_and_scopes_a_replies(seeded_db):
    parent = users.get_user(seed.PARENT)
    with seeded_db.begin() as conn:
        for classroom, teacher_id, child, guardian in [
            (seed.CLASS_STAR, seed.TEACHER, seed.CHILD, seed.PARENT_OTHER),
            (seed.CLASS_SUN, seed.TEACHER_OTHER, seed.CHILD_OTHER, seed.PARENT),
        ]:
            params = dict(org=seed.ORG, room=classroom, teacher=teacher_id, child=child, guardian=guardian, day=DAY)
            conn.execute(text("""
                INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:guardian,'other')
            """), params)
            entry = conn.execute(seed_text(conn, """
                INSERT INTO daily_note_inputs(org_id,classroom_id,author_id,note_date)
                VALUES (:org,:room,:teacher,:day) RETURNING *
            """, reads=('daily_note_inputs.activities', 'daily_note_inputs.supplies', 'daily_note_inputs.activity_items', 'daily_note_inputs.child_memos')), params).mappings().one()
            if classroom == seed.CLASS_SUN:
                review.enqueue(conn, entry)
            note_id = conn.scalar(seed_text(conn, """
                INSERT INTO daily_notes(org_id,input_id,child_id,note_date,content,status,confirmed_by,confirmed_at,sent_at)
                VALUES (:org,:key,:child,:day,CAST(:_pii_content AS jsonb),'sent',:teacher,now(),now()) RETURNING id
            """, writes={'_pii_content': 'daily_notes.content'}, defaults={'_pii_content': '{"items": []}'}), dict(params, key=entry["id"]))
            conn.execute(seed_text(conn, """
                INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body,source_note_id)
                VALUES (:org,:room,:child,:author,:client,'inquiry',:_pii_body,:note)
            """, writes={'_pii_body': 'requests.body'}, defaults={'_pii_body': '[TEST] 답장'}), dict(params, author=seed.PARENT_OTHER, client=str(note_id), note=note_id))

    def replies(room):
        items = notes.list_notes(parent, DAY, room, 1, 10, "created_at")["items"]
        return {n["child_id"]: n["replies"] for n in items}

    legacy = replies(seed.CLASS_STAR)
    assert len(legacy[seed.CHILD]) == 1
    assert replies(seed.CLASS_SUN) == {seed.CHILD_OTHER: []}
    assert replies(None) == {**legacy, seed.CHILD_OTHER: []}


def test_pending_skips_blocked_a_photos_before_limit(teacher, monkeypatch, seeded_db):
    design(monkeypatch, "a")
    data = seed.profile_photo(seed.CHILD).read_bytes()
    batch = [(data, media.inspect(data), None)] * 20
    blocked = {p["id"] for _ in range(5) for p in class_photos.create(teacher, seed.CLASS_STAR, DAY, batch)}
    assert len(blocked) == 100
    design(monkeypatch, "legacy")
    legacy = upload(teacher)
    with seeded_db.begin() as conn:
        conn.execute(text("""
            UPDATE class_photos SET created_at=now()-interval '8 minutes' WHERE id=ANY(:ids)
        """), dict(ids=list(blocked)))
        conn.execute(text("""
            UPDATE class_photos SET created_at=now()-interval '6 minutes' WHERE id=:id
        """), dict(id=legacy))
    assert set(class_photos.pending()) == blocked
    revoke(seed.PARENT, "ai_processing")
    monkeypatch.setattr(rules, "detect", lambda _: (200, []))
    pending = class_photos.pending()
    for pid in pending:
        class_photos.run(pid)
    assert not class_photos.pending()
    assert pending == [legacy]
    with seeded_db.begin() as conn:
        assert conn.scalar(text("SELECT status FROM class_photos WHERE id=:id"), dict(id=legacy)) == "ready"
        conn.execute(text("""
            INSERT INTO user_consents(org_id,user_id,item,terms_version) VALUES (:org,:parent,'ai_processing',:version)
        """), dict(org=seed.ORG, parent=seed.PARENT, version=CONSENT_VERSION))
    assert set(class_photos.pending()) == blocked
