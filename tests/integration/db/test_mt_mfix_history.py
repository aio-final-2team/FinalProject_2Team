"""[TEST] 실제 알림장 조회에는 본문 없는 확인 기록이 새 응답으로 섞이지 않는다."""

from dataclasses import replace

import pytest
from sqlalchemy import text

from app.core import config
from tests.integration.db.test_daily_notes_runner import BASE, draft, notes, teacher as teacher
from tests.integration.db.test_fx_qa24_fixtures import conflicting_supplies_notice

PRIVATE = "[TEST] 이력에 복사하지 않을 아이의 하루"


@pytest.mark.parametrize(("design", "level"), [("legacy", "basic"), ("a", "debug")])
def test_resolution_is_recorded_without_changing_note_response(db_client, teacher, seeded_db, monkeypatch, design, level):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design, log_detail=level))
    conflicting_supplies_notice(seeded_db)
    assert draft(db_client, teacher, activities=PRIVATE, supplies="내일 별빛축제 수건").status_code == 202
    note = next(row for row in notes(db_client, teacher) if row["open_checks"])
    response = db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher,
                              json={"resolved_checks": [c["id"] for c in note["open_checks"]]})
    assert response.status_code == 200, response.text
    with seeded_db.connect() as conn:
        records = conn.execute(text("""SELECT detail FROM events WHERE daily_note_id=:note
            AND action='daily_note_check_resolved' ORDER BY id"""), dict(note=note["id"])).scalars().all()
    assert len(records) == len(note["open_checks"])
    assert PRIVATE not in str(records)
    assert [(r["check_kind"], r["action"]) for r in records] == [(c["kind"], "keep") for c in note["open_checks"]]
    saved = next(row for row in notes(db_client, teacher) if row["id"] == note["id"])
    assert saved.keys() == note.keys()
    assert saved["open_checks"] == [] and saved["status"] == "draft"
    # 초안에서 빼 둔 준비물은 확인하면 원문 그대로 돌아오고, 나머지 글은 그대로예요.
    assert saved["content"]["items"][:-1] == note["content"]["items"]
    assert (saved["content"]["items"][-1]["key"], saved["content"]["items"][-1]["value"]) == ("supplies", "내일 별빛축제 수건")
    assert "daily_note_check_resolved" not in str(saved)
