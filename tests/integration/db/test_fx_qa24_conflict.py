"""[TEST] 통신문과 어긋난 준비물도 선생님 글을 지우지 않고, 통신문 줄과 함께 확인을 붙여요."""
from datetime import date

from app.api.schemas.actions import NotePatchIn
from app.core import users
from app.mock import seed
from app.modules.daily_notes import notes, runner
from tests.integration.db.test_fx_note_supplies import upload, start, saved
from tests.integration.db.test_fx_qa24_fixtures import differing, supplies_ai


def test_conflict_keeps_teacher_words_with_a_check(seeded_db, monkeypatch):
    sentence = "내일 별빛축제 수건"
    with seeded_db.begin() as conn:
        upload(conn, "12/21(월) 별빛축제 수건")
    supplies_ai(monkeypatch, differing)
    key = start(monkeypatch, date(2026, 12, 17), supplies=sentence)
    runner.run_daily_note_drafts(key)
    rows, holds = saved(seeded_db, key)
    assert holds == ["H1"]
    for row in rows:
        check, = [c for c in row["open_checks"] if c["item_key"] == "supplies"]
        assert (check["kind"], check["sentence"]) == ("date_check", sentence)
        assert "12/21(월) 별빛축제 수건" in check["action"]
        updated = notes.patch(users.get_user(seed.TEACHER), row["id"], NotePatchIn(resolved_checks=[check["id"]]))["note"]
        for content in (row["content"], updated["content"]):
            line, = [line for line in content["items"] if line["key"] == "supplies"]
            assert (line["value"], line["source"]["type"]) == (sentence, "teacher_input")
