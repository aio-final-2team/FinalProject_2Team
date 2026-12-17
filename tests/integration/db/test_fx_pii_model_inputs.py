"""[TEST] 알림장 작성과 검사에는 같은 원 다른 반 아이의 이름도 넘기지 않아요."""

from dataclasses import replace

import pytest
from sqlalchemy import text

from app.core import config
from app.mock import seed
from app.modules.daily_notes import review
from tests.integration.db.test_daily_note_graph_writer import (
    draft, echo_writer, graph_models as graph_models, notes, teacher as teacher,
)


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_only_this_child_in_models_and_saved_draft(db_client, seeded_db, teacher, monkeypatch, graph_models, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    monkeypatch.delenv("NOTE_GATHER", raising=False)
    models = graph_models(echo_writer, lambda _: {"checks": []})
    memo = "[TEST] 하늘이가 노을과 바다에게 블록을 건넸어요."
    masked = "[TEST] 하늘이가 ○○과 ○○에게 블록을 건넸어요."
    response = draft(db_client, teacher, [{"child_id": str(seed.CHILD), "memo": memo}])
    listed = notes(db_client, teacher, response)
    for model in models.values():
        [data] = model.inputs
        assert data["child_memo"] == masked
        assert "노을" not in str(data) and "바다" not in str(data)
    note = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    assert any(c["kind"] == "other_child" for c in note["open_checks"])
    with seeded_db.connect() as conn:
        assert review.active(conn, response.json()["input_id"]) == (design == "a")
        memos, content, original, checks = conn.execute(text("""
            SELECT i.child_memos,n.content,n.ai_original,n.open_checks
            FROM daily_notes n JOIN daily_note_inputs i ON i.id=n.input_id WHERE n.id=:note
        """), dict(note=note["id"])).one()
    assert memos[0]["memo"] == memo
    for saved in (content, original):
        assert next(line["value"] for line in saved["items"] if line["key"] == "child") == masked
    assert "노을" not in str(checks) and "바다" not in str(checks)
