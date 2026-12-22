"""[TEST] 실제 문서 날짜 충돌로 빠진 준비물도 교사 확인 후 돌아와요."""
from datetime import date

from app.api.schemas.actions import NotePatchIn
from app.core import users
from app.mock import seed
from app.modules.daily_notes import notes, runner
from tests.integration.db.test_fx_note_supplies import upload, start, saved


def test_date_conflict_restores_original_after_confirmation(seeded_db, monkeypatch):
    sentence = "내일 별빛축제 수건"
    with seeded_db.begin() as conn:
        upload(conn, "12/21(월) 별빛축제 수건")
    key = start(monkeypatch, date(2026, 12, 17), supplies=sentence)
    runner.run_daily_note_drafts(key)
    rows, holds = saved(seeded_db, key)
    assert holds == ["H1"]
    for row in rows:
        checks = [c for c in row["open_checks"] if c["item_key"] == "supplies"]
        assert checks and not any(line["key"] == "supplies" for line in row["content"]["items"])
        updated = notes.patch(users.get_user(seed.TEACHER), row["id"], NotePatchIn(
            resolved_checks=[c["id"] for c in checks]))["note"]
        assert next(line for line in updated["content"]["items"] if line["key"] == "supplies")["value"] == sentence
