"""[TEST] 실제 HTTP 마감·정정은 기존 권한과 멱등 저장을 거친다."""

import pytest
from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_daily_notes_runner import teacher as teacher
from tests.integration.db.test_fx_m6w7_close import DAY, ROOM, originals, sent as sent
from tests.integration.db.test_pr2fix_b import design


def payload(**extra):
    return dict(classroom_id=str(ROOM), note_date=str(DAY), child_id=str(seed.CHILD), **extra)


def post(client, path, body, actor=seed.TEACHER):
    return client.post(BASE + "/daily-notes/" + path, headers=auth(actor), json=body)


def test_empty_http_close_creates_one_teacher_review(db_client, seeded_db, monkeypatch):
    design(monkeypatch, "a")
    first = post(db_client, "close", payload())
    assert first.status_code == 202, first.text
    again = post(db_client, "close", payload())
    assert again.status_code == 200
    assert again.json()["input_id"] == first.json()["input_id"]
    with seeded_db.connect() as conn:
        row = conn.execute(text("SELECT r.kind,r.child_id,h.code FROM agent_reviews r JOIN agent_holds h "
                                "ON h.dispatch_id=r.dispatch_id")).one()
        assert tuple(row) == ("needs_info", seed.CHILD, "H5")
        assert not conn.scalar(text("SELECT count(*) FROM daily_notes"))
        assert conn.scalar(text("SELECT count(*) FROM cards WHERE subject_type='daily_note_batch' AND subject_id=:id"),
                           dict(id=first.json()["input_id"])) == 1


def test_http_revision_is_private_readable_and_idempotent(sent, db_client, seeded_db, monkeypatch):
    key, note = sent
    before = originals(seeded_db, key)
    body = payload(activities="[TEST] 종이배 새 활동", supplies="")
    first = post(db_client, "revisions", body)
    assert first.status_code == 202, first.text
    assert first.json() == dict(input_id=str(key), draft_status="succeeded", error=None)
    assert post(db_client, "revisions", body).status_code == 200
    with seeded_db.connect() as conn:
        rid = conn.scalar(text("SELECT review_id FROM daily_note_revisions"))
        assert conn.scalar(text("SELECT count(*) FROM daily_note_revisions")) == 1
    path = f"{BASE}/daily-notes/revisions/{rid}"
    detail = db_client.get(path, headers=auth(seed.TEACHER))
    assert detail.status_code == 200, detail.text
    assert detail.json()["daily_note_id"] == str(note)
    assert "종이배 새 활동" in str(detail.json()["content"])
    assert set(detail.json()) == {"daily_note_id", "version", "content"}
    for actor in (seed.TEACHER_OTHER, seed.PARENT, seed.DIRECTOR):
        assert db_client.get(path, headers=auth(actor)).status_code in (403, 404)
    # 이미 시작한 A 정정은 끈 뒤에도 같은 권한으로 읽는다.
    design(monkeypatch, "legacy")
    assert db_client.get(path, headers=auth(seed.TEACHER)).json() == detail.json()
    assert post(db_client, "revisions", body).status_code == 404
    assert originals(seeded_db, key) == before


@pytest.mark.parametrize("path,extra", [("close", {}), ("revisions", dict(activities="[TEST] 새 활동", supplies=""))])
@pytest.mark.parametrize("actor", [seed.TEACHER_OTHER, seed.PARENT, seed.DIRECTOR])
def test_http_close_rejects_other_class_and_roles(db_client, seeded_db, monkeypatch, path, extra, actor):
    design(monkeypatch, "a")
    assert post(db_client, path, payload(**extra), actor).status_code in (403, 404)
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM daily_note_inputs"))
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch"))


def test_legacy_and_existing_drafts_keep_their_contract(sent, db_client, seeded_db, monkeypatch):
    key, _ = sent
    before = originals(seeded_db, key)
    body = payload(activities="[TEST] 새 활동", supplies="")
    for name in ("legacy", "a"):
        design(monkeypatch, name)
        result = post(db_client, "drafts", body)
        assert result.status_code == 200
        assert result.json() == dict(input_id=str(key), draft_status="succeeded", error=None)
        assert post(db_client, "drafts", payload()).status_code == 422
    design(monkeypatch, "legacy")
    assert post(db_client, "close", payload()).status_code == 404
    assert post(db_client, "revisions", body).status_code == 404
    assert originals(seeded_db, key) == before
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch"))


@pytest.mark.parametrize("path,extra", [("close", dict(child_id=str(seed.CHILD_OTHER))),
                                        ("revisions", dict(activities=" ", supplies=""))])
def test_new_input_keeps_child_and_activity_validation(db_client, seeded_db, monkeypatch, path, extra):
    design(monkeypatch, "a")
    assert post(db_client, path, {**payload(), **extra}).status_code in (404, 422)
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM daily_note_inputs"))
