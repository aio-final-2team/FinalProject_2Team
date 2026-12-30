import json
from dataclasses import replace
from copy import deepcopy
from uuid import UUID
import pytest
from sqlalchemy import text
from app.core import db, users
from app.mock import seed
from app.modules.daily_notes import supplies_refresh as refresh, supplies
from tests.integration.db.test_daily_notes_runner import draft, notes, teacher as teacher
from tests.integration.db.test_fx_note_supplies import upload

@pytest.mark.parametrize("mode", ["clean", "failed", "newer", "material", "chosen", "closed"])
def test_refresh(db_client, teacher, seeded_db, monkeypatch, mode):
    assert draft(db_client, teacher).status_code == 202
    note = notes(db_client, teacher)[0]
    with seeded_db.begin() as conn:
        doc = upload(conn, "[TEST] 물통 안내")
        checks = [dict(id=k, item_key="child", kind="date_check", problem="[TEST] 관찰 확인") for k in ("keep", "resolved")]
        conn.execute(text("UPDATE daily_notes SET open_checks=CAST(:c AS jsonb) WHERE id=:id"), {"id": note["id"], "c": json.dumps(checks)})
    monkeypatch.setattr(refresh, "settings", replace(refresh.settings, data_backend="db", daily_note_writer="graph"))
    run = refresh.refresh; monkeypatch.setattr(refresh, "refresh", lambda *args: None)
    content = deepcopy(note["content"]); next(i for i in content["items"] if i["key"] == "supplies")["value"] = "[TEST] 1월 4일 물통"
    saved = db_client.patch(f"/api/v1/daily-notes/{note['id']}", headers=teacher, json={"content": content, "resolved_checks": ["resolved"]}).json()["note"]
    assert refresh.pending(saved["open_checks"]) and saved["status"] == "needs_check"
    def read(material, about):
        assert not db.holding()
        if mode == "chosen": db_client.patch(f"/api/v1/daily-notes/{note['id']}", headers=teacher, json={"resolved_checks": ["keep"]})
        if mode == "failed": raise TimeoutError("[TEST]")
        if mode == "newer":
            next(i for i in content["items"] if i["key"] == "supplies")["value"] = "[TEST] 새로 고친 준비물"
            assert db_client.patch(f"/api/v1/daily-notes/{note['id']}", headers=teacher, json={"content": content, "confirm": True, "resolved_checks": [c["id"] for c in saved["open_checks"]]}).status_code == 200
        with seeded_db.begin() as conn:
            if mode == "material": conn.execute(text("UPDATE document_chunks SET content='[TEST] 바뀐 안내' WHERE document_id=:id"), {"id": doc})
        return [dict(value=material["teacher"], conflict=mode == "closed", quotes=[])]
    monkeypatch.setattr(supplies.ai, "read", read)
    run(users.get_user(seed.TEACHER), UUID(note["id"]), saved["version"])
    found = next(n for n in notes(db_client, teacher) if n["id"] == note["id"])
    assert found["content"] == content and {c["id"] for c in found["open_checks"] if c["item_key"] == "child"} == (set() if mode in ("chosen", "newer") else {"keep"})
    assert refresh.pending(found["open_checks"]) == (mode == "newer")
    assert bool([c for c in found["open_checks"] if c["item_key"] == "supplies"]) == (mode not in ("clean", "chosen"))
