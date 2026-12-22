"""[TEST] 작성기·아이별 실패·여러 줄 충돌에서 교사 준비물의 출구를 보장해요."""
from datetime import date

import pytest

from app.api.schemas.actions import NotePatchIn
from app.core import users
from app.core.care import sync_request_note
from app.mock import seed
from app.modules.daily_notes import runner, notes, stub_writer
from tests.integration.db.test_fx_note_supplies import start, saved, upload


@pytest.mark.parametrize("mode", ["omit", "invent", "missing_child", "invalid_child"])
@pytest.mark.parametrize("design", ["a", "legacy"])
def test_writer_and_failed_child_preserve_teacher_supplies(seeded_db, monkeypatch, mode, design):
    sentence = "[TEST] 여벌 수건\n개인 물통"
    key = start(monkeypatch, date(2026, 12, 17), supplies=sentence, design=design)
    def write(payload, *_args, **_kwargs):
        rows = stub_writer.write(payload)
        for row in rows:
            row["content"]["items"] = [line for line in row["content"]["items"] if line["key"] != "supplies"]
            if mode == "invent":
                row["content"]["items"].append(dict(key="supplies", label="준비물", value="[TEST] 지어낸 장난감",
                                                    source=dict(type="teacher_input")))
        if mode == "missing_child":
            rows.pop()
        if mode == "invalid_child":
            rows[0]["content"]["items"] = []
        return rows
    monkeypatch.setattr(runner, "_write", write)
    runner.run_daily_note_drafts(key)
    rows, _ = saved(seeded_db, key)
    for row in rows:
        assert [line["value"] for line in row["content"]["items"] if line["key"] == "supplies"] == [sentence]
        content, _ = sync_request_note(row["content"], row["open_checks"],
                                      dict(request_id="[TEST] request", type="inquiry", text="[TEST] 문의"))
        assert content == row["content"]


def test_one_conflicting_line_restores_entire_multiline_input(seeded_db, monkeypatch):
    sentence = "[TEST] 개인 물통\n내일 별빛축제 수건"
    with seeded_db.begin() as conn:
        upload(conn, "12/21(월) 별빛축제 수건")
    key = start(monkeypatch, date(2026, 12, 17), supplies=sentence)
    runner.run_daily_note_drafts(key)
    rows, holds = saved(seeded_db, key)
    assert holds == ["H1"]
    for row in rows:
        checks = [c for c in row["open_checks"] if c["item_key"] == "supplies"]
        assert checks and checks[0]["sentence"] == sentence
        updated = notes.patch(users.get_user(seed.TEACHER), row["id"], NotePatchIn(
            resolved_checks=[c["id"] for c in checks]))["note"]
        assert next(line["value"] for line in updated["content"]["items"] if line["key"] == "supplies") == sentence


@pytest.mark.parametrize("code", ["H1", "H2", "H3", "H7", None])
def test_any_supplies_hold_keeps_resolvable_teacher_sentence(seeded_db, monkeypatch, code):
    from app.modules.daily_notes import review
    from app.modules.orchestration.interfaces import Hold, HoldCode
    sentence = "[TEST] 수건과 물통"
    monkeypatch.setattr(review, "supplies_lines", lambda *_args, **_kwargs: ([], Hold(HoldCode(code), "[TEST] 확인") if code else None))
    key = start(monkeypatch, date(2026, 12, 17), supplies=sentence)
    runner.run_daily_note_drafts(key)
    rows, holds = saved(seeded_db, key)
    assert holds == ([code] if code else [])
    for row in rows:
        checks = [c for c in row["open_checks"] if c["item_key"] == "supplies"]
        assert checks and checks[0]["sentence"] == sentence
        updated = notes.patch(users.get_user(seed.TEACHER), row["id"], NotePatchIn(
            resolved_checks=[c["id"] for c in checks]))["note"]
        assert next(line["value"] for line in updated["content"]["items"] if line["key"] == "supplies") == sentence


def test_care_sync_preserves_teacher_supplies():
    content = {"items": [dict(key="supplies", label="준비물", value="[TEST] 수건",
                              source=dict(type="teacher_input"))]}
    request = dict(request_id="[TEST] care", type="medication", text="[TEST] 투약 부탁", care={})
    for remove in (False, True):
        synced, _ = sync_request_note(content, [], request, remove=remove)
        assert next(line for line in synced["items"] if line["key"] == "supplies") == content["items"][0]


def test_deleted_observation_fallback_keeps_teacher_supplies(seeded_db, monkeypatch):
    from sqlalchemy import text
    day = date(2026, 12, 17)
    sentence = "[TEST] 개인 수건"
    with seeded_db.begin() as conn:
        record = conn.scalar(text("""INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,'[TEST] 블록 관찰',:teacher) RETURNING id"""),
            dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=day, teacher=seed.TEACHER))
    key = start(monkeypatch, day, supplies=sentence)
    def write(payload, *_args, **_kwargs):
        rows = stub_writer.write(payload)
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE daily_records SET deleted_at=now() WHERE id=:id"), dict(id=record))
        return rows
    monkeypatch.setattr(runner, "_write", write)
    runner.run_daily_note_drafts(key)
    rows, _ = saved(seeded_db, key)
    child = next(row for row in rows if row["child_id"] == seed.CHILD)
    assert any(c["kind"] == "draft_failed" for c in child["open_checks"])
    assert next(line["value"] for line in child["content"]["items"] if line["key"] == "supplies") == sentence


@pytest.mark.parametrize("mode", ["empty_close", "writer_error"])
def test_unsaved_batch_cannot_send_without_teacher_supplies(seeded_db, monkeypatch, mode):
    from sqlalchemy import text
    from app.api.schemas.actions import NoteBatchIn
    from app.core.errors import ApiError
    key = start(monkeypatch, date(2026, 12, 17), supplies="[TEST] 개인 수건")
    if mode == "empty_close":
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE daily_note_inputs SET activities='' WHERE id=:id"), dict(id=key))
    else:
        def fail(*_args, **_kwargs):
            raise RuntimeError("[TEST] 작성기 실패")
        monkeypatch.setattr(runner, "_write", fail)
    runner.run_daily_note_drafts(key)
    with pytest.raises(ApiError, match="NOTE_BATCH_BLOCKED"):
        notes.send(users.get_user(seed.TEACHER), NoteBatchIn(classroom_id=seed.CLASS_STAR, note_date=date(2026, 12, 17)))
