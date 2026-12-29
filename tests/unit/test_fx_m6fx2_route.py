"""[TEST] 실제 측정의 A 마감도 HTTP와 같은 접수 함수를 쓴다."""

from datetime import date
from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID, uuid4
from unittest.mock import Mock
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.api.routes import resources
from app.api.schemas.actions import NoteBatchIn, NoteCloseIn, NoteRevisionIn
from app.core import config
from app.modules.daily_notes import notes, runner
from app.main import app
from tools.eval_compare import real


@pytest.mark.parametrize("activity,handler", [(None, "close_notes"), ("[TEST] 새 활동", "propose_note_revision")])
@pytest.mark.parametrize("status,created", [("succeeded", True), ("succeeded", False), ("queued", True)])
def test_measurement_uses_the_http_entry(monkeypatch, activity, handler, status, created):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    key, teacher, received = uuid4(), object(), []
    stage = SimpleNamespace(classroom_id=str(uuid4()), child_id=str(uuid4()), today=date(2026, 12, 1),
                            activities=activity, activity_items=[])

    def accept(body, response, background_tasks, user):
        received.append(body)
        assert user is teacher
        if not created:
            response.status_code = 200
        return dict(input_id=key, draft_status=status, error=None)

    def bypass(*args, **kwargs):
        pytest.fail("측정이 HTTP 접수 함수를 우회했어요")

    monkeypatch.setattr(resources, handler, accept, raising=False)
    monkeypatch.setattr(notes, "draft", bypass)
    run = Mock()
    monkeypatch.setattr(runner, "run_daily_note_drafts", run)
    assert config.settings.agent_design == "a"
    assert real._close(stage, teacher) == (key if created else None)
    assert received[0].child_id == UUID(stage.child_id)
    assert received[0].classroom_id == UUID(stage.classroom_id)
    if status == "queued":
        run.assert_called_once_with(key)
    else:
        run.assert_not_called()


@pytest.mark.parametrize("schema,extra", [(NoteCloseIn, dict(activities="[TEST] 잘못 보낸 활동")),
                                         (NoteRevisionIn, dict(activities=" ", supplies="")),
                                         (NoteRevisionIn, dict(activities="[TEST]\x00", supplies=""))])
def test_new_inputs_reuse_validation_and_do_not_drop_activity(schema, extra):
    with pytest.raises(ValidationError):
        schema(classroom_id=uuid4(), note_date=date(2026, 12, 1), **extra)


def test_existing_drafts_openapi_contract_stays_identical():
    saved = yaml.safe_load((Path(__file__).resolve().parents[2] / "contracts/openapi.yaml").read_text())
    generated = app.openapi()
    path = "/api/v1/daily-notes/drafts"
    assert generated["paths"][path] == saved["paths"][path]
    for name in ("NoteDraftIn", "DraftResponse"):
        assert generated["components"]["schemas"][name] == saved["components"]["schemas"][name]
    assert set(NoteBatchIn.model_fields) == {"classroom_id", "note_date"}
    assert all(field.is_required() for field in NoteBatchIn.model_fields.values())
