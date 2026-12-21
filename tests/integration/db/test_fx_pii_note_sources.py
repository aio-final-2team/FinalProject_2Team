"""[TEST] 교사가 두 반을 맡아도 문서의 적용 반은 아이별로 확인해요."""

from dataclasses import replace

import pytest
from sqlalchemy import text

from app.core.pii_fields import pii_text

from app.core import config
from app.mock import seed
from tests.integration.db.test_daily_notes_runner import BASE, draft, notes, teacher as teacher
from tests.integration.db.test_pr2fix_c import confirm_and_send, move_child


@pytest.mark.parametrize("design", ["legacy", "a"])
@pytest.mark.parametrize("sent", [False, True], ids=["patch", "correct"])
def test_document_must_cover_child_classroom(db_client, seeded_db, teacher, monkeypatch, design, sent):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    with seeded_db.begin() as conn:
        conn.execute(text("""
            INSERT INTO classroom_staff(org_id,classroom_id,user_id) VALUES (:org,:room,:teacher)
        """), dict(org=seed.ORG, room=seed.CLASS_SUN, teacher=seed.TEACHER))
        doc = conn.scalar(pii_text("""
            INSERT INTO documents(org_id,title,doc_type,source,visibility,ingest_status,content_sha256)
            VALUES (:org,:pii_value,'notice','virtual','parents','succeeded','test-note-scope') RETURNING id
        """, writes={'pii_value': 'documents.title'}, defaults={'pii_value': '[TEST] 안내'}), dict(org=seed.ORG))

    def include(room):
        with seeded_db.begin() as conn:
            conn.execute(text("""
                INSERT INTO document_classrooms(org_id,document_id,classroom_id) VALUES (:org,:doc,:room)
            """), dict(org=seed.ORG, doc=doc, room=room))

    assert draft(db_client, teacher, supplies="").status_code == 202
    if sent:
        confirm_and_send(db_client, teacher)

    def current():
        return next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))

    def save(note, value):
        path = f"{BASE}/daily-notes/{note['id']}"
        item = dict(key="day", label="오늘 하루", value=value,
                    source=dict(type="document", document_id=str(doc), document_title="[TEST] 안내"))
        body = dict(version=note["version"], content={"items": [item]})
        if sent:
            return db_client.post(path + "/correct", headers=teacher, json=dict(body, reason_text="[TEST] 정정"))
        return db_client.patch(path, headers=teacher, json=body)

    assert save(current(), "[TEST] 원 전체").status_code == 200
    include(seed.CLASS_SUN)
    before = current()
    response = save(before, "[TEST] 다른 반 전용")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_FAILED" and error["details"]["field"] == "content.items[].source.document_id"
    after = current()
    assert (after["version"], after["content"]) == (before["version"], before["content"])
    include(seed.CLASS_STAR)
    shared = save(after, "[TEST] 두 반 공통")
    assert shared.status_code == 200

    move_child(seeded_db)
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM document_classrooms WHERE document_id=:doc AND classroom_id=:room"),
                     dict(doc=doc, room=seed.CLASS_SUN))
    assert save(shared.json()["note"], "[TEST] 옮기기 전 반 전용").status_code == 422
