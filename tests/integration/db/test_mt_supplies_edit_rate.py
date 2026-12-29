"""[TEST] 시스템이 확인을 붙이거나 채운 준비물은 교사 수정으로 세지 않고, 교사가 고친 준비물만 센다."""

from dataclasses import replace
from datetime import datetime

import pytest
from sqlalchemy import text

from app.core import config
from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes.review import next_attendance
from tests.integration.db.test_daily_notes_runner import BASE, batch, draft, notes, teacher as teacher
from tests.integration.db.test_fx_note_supplies import upload
from tests.integration.db.test_fx_qa24_fixtures import conflicting_supplies_notice, supplies_ai
from tests.integration.db.test_photos import auth

SUPPLIES = "내일 별빛축제 수건"


def send_all(client, teacher, edited=None):
    """한 아이만 고친 준비물로 확인하고 나머지는 확인만 눌러 보낸다."""
    rows = notes(client, teacher)
    for row in rows:
        body = dict(confirm=True, resolved_checks=[c["id"] for c in row["open_checks"]])
        if edited and row is rows[0]:
            items = [i for i in row["content"]["items"] if i["key"] != "supplies"]
            body["content"] = {**row["content"], "items": [*items, dict(
                key="supplies", label="준비물", value=edited, source=dict(type="teacher_input"))]}
        response = client.patch(f"{BASE}/daily-notes/{row['id']}", headers=teacher, json=body)
        assert response.status_code == 200, response.text
    sent = client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert sent.json()["sent_count"] == len(rows) == 20, sent.text
    return rows[0]["id"]


def edits(engine):
    with engine.connect() as conn:
        return {str(r.daily_note_id): r.edit for r in conn.execute(text(
            "SELECT daily_note_id,detail->'edit' AS edit FROM events WHERE action='daily_note_sent'"))}


@pytest.fixture(params=["legacy", "a"])
def design(request, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=request.param))
    return request.param


def test_checked_supplies_are_not_an_edit(db_client, teacher, seeded_db, design, monkeypatch):
    conflicting_supplies_notice(seeded_db, monkeypatch)
    assert draft(db_client, teacher, supplies=SUPPLIES).status_code == 202
    send_all(db_client, teacher)
    rows = edits(seeded_db)
    assert len(rows) == 20
    assert {(r["unchanged"], r["edit_distance"]) for r in rows.values()} == {(True, 0)}
    item, = db_client.get(BASE + "/staff/insights/edits", headers=auth(seed.DIRECTOR)).json()["items"]
    assert (item["count"], item["unchanged_rate"], item["avg_edit_ratio"]) == (20, 1, 0)


def test_changed_supplies_are_still_an_edit(db_client, teacher, seeded_db, design, monkeypatch):
    conflicting_supplies_notice(seeded_db, monkeypatch)
    assert draft(db_client, teacher, supplies=SUPPLIES).status_code == 202
    changed = send_all(db_client, teacher, edited="내일 별빛축제 물통")
    rows = edits(seeded_db)
    assert not rows[changed]["unchanged"] and rows[changed]["edit_distance"] > 0
    assert sum(r["unchanged"] for r in rows.values()) == 19


def test_supplies_filled_from_notice_are_not_an_edit(db_client, teacher, seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    today = datetime.now(KST).date()
    with seeded_db.begin() as conn:
        upload(conn, f"{next_attendance(today):%Y-%m-%d} 별빛축제 수건", effective=today)
    supplies_ai(monkeypatch, lambda material: [dict(value="수건을 보내 주세요.", conflict=False, quotes=[],
        document_id=doc["document_id"], document_title=doc["title"]) for doc in material["documents"] if "별빛축제" in doc["content"]])
    assert draft(db_client, teacher, supplies="").status_code == 202
    line, = [i for i in notes(db_client, teacher)[0]["content"]["items"] if i["key"] == "supplies"]
    assert line["source"]["type"] == "document"
    send_all(db_client, teacher)
    assert {(r["unchanged"], r["edit_distance"]) for r in edits(seeded_db).values()} == {(True, 0)}
