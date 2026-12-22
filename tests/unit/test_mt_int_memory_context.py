"""[TEST] 아이별 기억은 기존 알림장 기록 맥락 안에서도 이어져요."""

from dataclasses import replace

from app.core import ai_runs, config
from app.mock import seed
from app.modules.daily_notes.audit import Batch
from app.modules.memories import records


def test_selected_memory_ids_survive_existing_note_scope(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db"))
    child = {"child_id": str(seed.CHILD)}
    batch = Batch({"input_id": "[TEST] batch"}, seed.ORG)
    source_token = records._sources.set({"None": (1,), str(seed.CHILD): (2,)})

    @records.note_child
    def write(payload, child):
        with payload.scope(child, "writer"):
            run = ai_runs._current.get()
            assert run.memories == (1, 2)
            assert run.meta["child"] == str(seed.CHILD)
            assert run.meta["target_type"] == "note"
            return "[TEST] response"

    try:
        with ai_runs.ai_run("daily_note", "writer", org_id=seed.ORG):
            assert write(batch, child) == "[TEST] response"
    finally:
        records._sources.reset(source_token)
    assert ai_runs._current.get() is None
