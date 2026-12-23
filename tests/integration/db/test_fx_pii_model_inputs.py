"""[TEST] 알림장 작성과 검사에는 같은 원 다른 반 아이의 이름도 넘기지 않아요."""

from dataclasses import replace

import pytest
from sqlalchemy import text

from app.core import config
from app.mock import seed
from app.modules.daily_notes import review
from app.modules.documents import reply_service  # noqa: F401 - 대역 설치 전에 실제 모델 기반 클래스를 불러와요
from tests.integration.db.test_daily_note_graph_writer import (
    draft, echo_writer, graph_models as graph_models, notes, teacher as teacher,
)


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_only_this_child_in_models_and_saved_draft(db_client, seeded_db, teacher, monkeypatch, graph_models, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    monkeypatch.delenv("NOTE_GATHER", raising=False)
    models = graph_models(echo_writer, lambda _: {"checks": []})
    memo = "[TEST] 하늘이가 노을과 바다에게 블록을 건넸어요."
    response = draft(db_client, teacher, [{"child_id": str(seed.CHILD), "memo": memo}])
    listed = notes(db_client, teacher, response)
    for model in models.values():
        # 준비물 쓰기는 반 공통 준비물 원문만 받아요. 어느 호출에도 다른 아이 이름은 없어야 해요.
        assert "노을" not in str(model.inputs) and "바다" not in str(model.inputs)
        [data] = [value for value in model.inputs if "child_memo" in value]
        assert all(set(value) == {"kind", "text"} for value in model.inputs if value is not data)
        first, second = data["child_memo"].removeprefix("[TEST] 하늘이가 ").split("에게 블록", 1)[0].split("과 ")
        assert first != second and all(t.startswith("⟪") and t.endswith("⟫") for t in (first, second))
        assert data["child_memo"] == f"[TEST] 하늘이가 {first}과 {second}에게 블록을 건넸어요."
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
        assert next(line["value"] for line in saved["items"] if line["key"] == "child") == memo
    assert "노을" in str(checks) and "바다" in str(checks)
    assert "⟪" not in str((content, original, checks)) and "○○" not in str((content, original, checks))
