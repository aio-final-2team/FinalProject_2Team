"""[TEST] 자리표의 괄호 손상은 복원하고, 이름을 잃은 답은 사람에게 인계해요."""

from dataclasses import replace

import pytest
from sqlalchemy import text

from app.core import config
from app.mock import seed
from app.modules.documents import reply_service  # noqa: F401 - 모델 대역 설치 전에 실제 기반 클래스를 불러와요
from tests.integration.db.test_cards import auth
from tests.integration.db.test_daily_note_graph_writer import (
    echo_writer, graph_models as graph_models, teacher as teacher,
)
from tests.integration.db.test_daily_notes_runner import BASE, batch, draft, notes
from tests.integration.db.test_pr2fix_c import confirm_and_send


def assert_no_tokens(value):
    assert all(marker not in str(value) for marker in ("⟪", "⟫", "아이:", "○○")), value


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_note_ai_original_and_parent_send_restore_names(db_client, seeded_db, monkeypatch, teacher, graph_models, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    monkeypatch.delenv("NOTE_GATHER", raising=False)
    models = graph_models(echo_writer, lambda _: dict(checks=[]))
    memo = "[TEST] 하늘이가 노을과 바다에게 블록을 건넸어요."
    assert draft(db_client, teacher, supplies="", child_memos=[dict(child_id=str(seed.CHILD), memo=memo)]).status_code == 202
    listed = notes(db_client, teacher)
    target = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    assert any(c["kind"] == "other_child" for c in target["open_checks"])
    for model in models.values():
        [data] = model.inputs
        assert "노을" not in str(data) and "바다" not in str(data)
        assert data["child_memo"].count("⟪아이") == 2
    confirm_and_send(db_client, teacher)
    parent = db_client.get(BASE + "/daily-notes", headers=auth(seed.PARENT), params={"date": batch()["note_date"]})
    assert parent.status_code == 200
    with seeded_db.connect() as conn:
        content, original, checks = conn.execute(text(
            "SELECT content,ai_original,open_checks FROM daily_notes WHERE id=:id"), dict(id=target["id"])).one()
    assert_no_tokens((content, original, checks, parent.json()))
    for saved in (content, original):
        assert next(line["value"] for line in saved["items"] if line["key"] == "child") == memo
    assert memo in str(parent.json())


@pytest.mark.parametrize("design", ["legacy", "a"])
@pytest.mark.parametrize("damage", ["truncate", "strip_brackets", "anonymous"])
def test_damaged_note_placeholder_restores_or_is_held_before_send(db_client, seeded_db, monkeypatch, teacher, graph_models, design, damage):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    monkeypatch.delenv("NOTE_GATHER", raising=False)

    def broken(data):
        value = data["child_memo"]
        return dict(child={"truncate": value.replace("⟫", ""),
                           "strip_brackets": value.replace("⟪", "").replace("⟫", ""),
                           "anonymous": "○○와 놀았어요."}[damage])

    graph_models(broken, lambda _: dict(checks=[]))
    assert draft(db_client, teacher, supplies="", child_memos=[dict(
        child_id=str(seed.CHILD), memo="[TEST] 노을과 블록 놀이")]).status_code == 202
    target = next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))
    assert target["status"] == "needs_check"
    held = damage == "anonymous"
    assert any(c["kind"] == ("draft_failed" if held else "other_child") for c in target["open_checks"])
    assert db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).status_code == 409
    if not held:
        confirm_and_send(db_client, teacher)
    with seeded_db.connect() as conn:
        stored = conn.execute(text("SELECT content,ai_original,open_checks,sent_at FROM daily_notes WHERE id=:id"),
                              dict(id=target["id"])).one()
    assert (stored.sent_at is None) == held
    if not held:
        assert "[TEST] 노을과 블록 놀이" in str((stored.content, stored.ai_original))
    assert_no_tokens(stored)
